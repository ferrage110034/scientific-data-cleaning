"""Published aggregate cells, deterministic validation and adjudication."""
import csv
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from pathlib import Path


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def pairs(items):
    result = dict(items)
    require(len(result) == len(items), 'Repeated JSON key')
    return result


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=pairs,
                      parse_constant=lambda s: require(False, 'Invalid JSON constant '+s))


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf8')


def rows(path, plan):
    cleanup = plan.get('header_cleanup') or {}
    with path.open(encoding=plan.get('encoding', 'utf-8-sig'), newline='') as f:
        reader = csv.DictReader(f, delimiter=plan.get('delimiter', '\t' if path.suffix=='.tsv' else ','), strict=True)
        keys = reader.fieldnames
        require(keys and len(set(keys))==len(keys) and all(x.strip() for x in keys), 'Bad header: '+path.name)
        # Headers padded with spaces ("a , val ") are normalised to the names the plan
        # was built from, so lookups by column name resolve.
        rename = {k: cleanup.get(k, k) for k in keys}
        for i, row in enumerate(reader, 1):
            # A ragged row (one column short or long) is a *data-quality finding*, not a
            # reason to abort the whole table: pad short rows with "" and fold extras
            # under a synthetic column so nothing is silently lost.
            if None in row or None in row.values():
                extra = row.pop(None, None) if None in row else None
                row = {k: ('' if v is None else v) for k, v in row.items() if k is not None}
                if extra:
                    row['__extra__'] = '|'.join(str(x) for x in extra)
                yield {'__ragged_row__': str(i), **{rename.get(k, k): v for k, v in row.items()}}
                continue
            yield {rename.get(k, k): v for k, v in row.items()}


def csv_out(path, columns, data):
    with path.open('w', newline='', encoding='utf8') as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator='\n', extrasaction='ignore')
        w.writeheader()
        w.writerows(data)


def num(text, decimal='.'):
    s = str(text).strip().translate(str.maketrans('−０１２３４５６７８９．＋－', '-0123456789.+-'))
    if decimal == ',':
        require('.' not in s, 'ambiguous decimal')
        s = s.replace(',', '.')
    require(bool(re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,3})?', s)), 'invalid decimal')
    x = Decimal(s)
    require(len(x.as_tuple().digits)<=120 and abs(x.adjusted())<=200, 'outside precision budget')
    return x


def measurement(rec, rule):
    s = rec['raw'].strip()
    if not s or s in rule.get('missing', {}):
        rec['missing'] = True
        return rule.get('missing', {}).get(s, 'blank'), 'exclude'
    if re.fullmatch(r'(?:[<>]=?|[≤≥])\s*(?:LOD|LOQ|[0-9]+(?:[.,][0-9]+)?(?:[eE][+-]?[0-9]+)?)', s, re.I):
        return 'censored', 'exclude'
    u = rec['raw_unit'].strip()
    u = rule.get('aliases', {}).get(u, u)
    if u not in rule['units']:
        return 'unknown_unit', 'review'
    try:
        x = num(s, rule.get('decimal', '.'))
    except (ValueError, InvalidOperation):
        return 'invalid_number', 'review'
    a, b = map(num, rule['units'][u])
    require(a > 0, 'unit factor must be positive')
    with localcontext() as ctx:
        ctx.prec = 1200
        y = x*a+b
    rec.update(parsed=str(x), factor=str(a), offset=str(b), candidate=str(y),
               converted=(a!=1 or b!=0 or rec['raw_unit']!=rec['unit']),
               reformatted=(rec['raw']!=str(x)))
    low, high = rule.get('bounds', [None, None])
    if ((low is not None and y<num(low)) or (high is not None and y>num(high)) or
            (rule.get('integer') and y!=y.to_integral_value()) or (rule.get('no_zero') and not y)):
        return 'out_of_range', 'review'
    if 'ratio' in rule:
        q = rule['ratio']
        h, n = (rec['source_row'][q[k]].strip() for k in ('numerator','denominator'))
        missing = q.get('missing', ['', 'NA'])
        if any(v not in missing and not re.fullmatch('[0-9]+',v) for v in (h,n)):
            return 'bad_counts', 'review'
        if (n not in missing and int(n)==0) or (h not in missing and n not in missing and int(h)>int(n)):
            return 'bad_counts', 'review'
        if h in missing or n in missing:
            return 'unverifiable', 'keep' if q.get('keep_unverified') else 'review'
        gap = abs(Fraction(y) - Fraction(int(h),int(n))*Fraction(str(q['scale'])))
        rec['gap'] = str(gap)
        if gap > Fraction(str(q['tolerance'])):
            return 'ratio_conflict', 'review'
        return 'consistent', 'keep'
    if 'warn' in rule:
        lo, hi = map(num,rule['warn'])
        if not lo<=y<=hi:
            return 'warning', 'keep'
    return 'valid', 'keep'


def lookup_key(value, spec):
    return value.strip().casefold() if spec.get('fold') else value


def collect(root, plan):
    require(plan['key'] and plan['measures'] and plan['metrics'], 'Empty key, measures or rules')
    for m,rule in plan['metrics'].items():
        require(rule.get('source') and rule.get('decimal','.') in ('.',','),m+': check source and decimal')
        if rule['target'] in rule['units']:
            require(tuple(map(num,rule['units'][rule['target']]))==(1,0),m+': target must map to itself')
        lo,hi=rule.get('bounds',[None,None])
        require(lo is None or hi is None or num(lo)<=num(hi),m+': reversed bounds')
        if 'ratio' in rule:
            require(num(rule['ratio']['tolerance'])>=0,m+': negative tolerance')
    joins = []
    for spec in plan.get('joins', []):
        index = {}
        for row in rows(root/spec['file'], spec):
            k = lookup_key(row[spec['on']], spec)
            require(k.strip() and k not in index, 'Nonunique/blank mapping: '+k)
            index[k] = row[spec['take']]
        joins.append((spec,index))
    records, seen = [], set()
    table = list(plan['records']) if 'records' in plan else list(rows(root/plan['file'], plan))
    for pos, original in enumerate(table,1):
        require(all(isinstance(x,str) for x in original.values()), 'Keep source cells as strings')
        r = original.copy()
        missing_joins = []
        for spec,index in joins:
            raw = r[spec['source']]
            if 'prefix' in spec:
                raw = raw.split(spec['prefix'],1)[0]
            col = spec['as']
            require(col not in r,'Lookup shadows column '+col)
            r[col] = index.get(lookup_key(raw,spec),'')
            if not r[col].strip():
                missing_joins.append(col)
        rid = r[plan['id']] if plan.get('id') else str(pos)
        # A duplicate source ID is a *primary-key conflict*: report it, but do not abort
        # the table. Rename the colliding record so both rows survive in the ledger and
        # mark it, instead of crashing the whole case on the first collision.
        key_conflict = False
        if not rid.strip():
            rid = str(pos)
            key_conflict = True
        if rid in seen:
            key_conflict = True
            base = rid
            n = 1
            while rid in seen:
                n += 1
                rid = '%s#%d' % (base, n)
        seen.add(rid)
        for spec in plan['measures']:
            field = spec['value']
            metric = r[spec['metric_col']] if 'metric_col' in spec else spec['metric']
            m = plan.get('metric_aliases',{}).get(metric,metric)
            unit = r[spec['unit_col']] if 'unit_col' in spec else spec['unit']
            key = [r[k] for k in plan['key']]+[m]
            rule = plan['metrics'].get(m)
            loc = r[plan['ref']] if plan.get('ref') else f"{plan.get('file','inline')}:{pos}"
            rec = dict(rid=rid, row=pos, field=field, locator=loc+':'+field, source_row=original,
                       mapped={spec['as']:r[spec['as']] for spec,_ in joins}, key=key,
                       metric=m, raw=r[field], raw_unit=unit, candidate='', unit='', missing=False,
                       rule=plan['source'], converted=False, reformatted=False, winner='',
                       priority=int(r[plan['priority']]) if plan.get('priority') and not missing_joins else 0,
                       compare=[r[k] for k in plan.get('compare',[])])
            if key_conflict:
                rec['id_conflict'] = True
            if not rule:
                state, action = 'unknown_metric','review'
            else:
                rec.update(rule=rule['source'],unit=rule['target'])
                state,action = measurement(rec,rule)
            rec['measurement_state'] = state
            if missing_joins:
                rec['unmapped'] = missing_joins
                state,action = 'unmapped','review'
            elif not loc.strip() or not all(x.strip() for x in key):
                state,action = 'incomplete_key_or_ref','review'
            rec.update(state=state, action=action)
            records.append(rec)
    require(len({(x['rid'],x['field']) for x in records})==len(records),'Overlapping measure columns')
    return records


def adjudicate(records, plan):
    groups = defaultdict(list)
    for r in records:
        if r['state'] not in ('unmapped','incomplete_key_or_ref','unknown_metric'):
            groups[tuple(r['key'])].append(r)
    results=[]
    for k, members in groups.items():
        valid = [r for r in members if r['action']=='keep']
        if len(members)<2:
            if valid: valid[0]['winner']=valid[0]['rid']
            continue
        best = max((r['priority'] for r in valid),default=None)
        tier = [r for r in valid if r['priority']==best]
        def signature(r): return Decimal(r['candidate']),r['unit'],tuple(r['compare'])
        ambiguous = len({signature(r) for r in tier})>1 or (len(valid)!=len(members) and not plan.get('eligible_only'))
        winner = min(tier,key=lambda r:r['rid']) if tier and not ambiguous else None
        for r in valid:
            if winner is None:
                r['action']='conflict'
            else:
                r['winner']=winner['rid']
                if r is not winner:
                    r['action']='equivalent' if signature(r)==signature(winner) else 'superseded'
        results.append(dict(key=list(k),members=sorted(r['rid'] for r in members),eligible=sorted(r['rid'] for r in valid),
                            winner=winner['rid'] if winner else None,reason='none eligible' if not valid else
                            'conflicting tier or incomplete evidence' if not winner else 'priority then stable source id'))
    return results


def stats(records):
    n=len(records)
    missing=sum(r['missing'] for r in records)
    comparable=sum('gap' in r for r in records)
    conflicts=sum(r['measurement_state']=='ratio_conflict' for r in records)
    return dict(cells=n,kept=sum(r['action']=='keep' for r in records),missing=missing,
                missing_rate=missing/n if n else None,conversions=sum(r['converted'] for r in records),
                formatting=sum(r['reformatted'] for r in records),comparable=comparable,ratio_conflicts=conflicts,
                conflict_rate=conflicts/comparable if comparable else None,
                states=dict(Counter(r['state'] for r in records)),actions=dict(Counter(r['action'] for r in records)))


def summarize(records,groups):
    qc=stats(records)
    qc.update(source_rows=len({r['row'] for r in records}),groups=groups)
    for field in ('field','metric'):
        partitions=defaultdict(list)
        for r in records: partitions[r[field]].append(r)
        qc['by_'+field]={k:stats(v) for k,v in partitions.items()}
    return qc
