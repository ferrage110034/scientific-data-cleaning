"""LedgerLab: turn a workorder mapping into a reviewable case delivery."""
import argparse
import csv
import hashlib
import json
import platform
import shutil
import sys
import tempfile
from pathlib import Path
from ledger import adjudicate, collect, csv_out, dump, load, require, summarize
from qc_stats import statistics_from_ledger as qc_statistics
from qc_stats import data_quality_from_ledger as qc_quality
from qc_stats import chart_selection as qc_chart_selection
from qc_figures import emit_qc_figures
from plan_from_case import plan_from_case_files as derive_plan

SKILL_VERSION = '1.3.1'


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def under(root, name):
    path = (root/name).resolve()
    require(root.resolve() in path.parents, 'Path outside data directory: '+name)
    return path


def get(data, key):
    for k in key.split('.'):
        if not isinstance(data,dict) or k not in data:
            return None
        data=data[k]
    return data


def issues(contract, value, root, prefix=''):
    """Required fields, nested maps, basic JSON Schema types and literal artifact paths."""
    bad=[]
    if prefix=='' and isinstance(contract,list):
        contract={'required_fields':contract}
    if isinstance(contract,dict):
        if 'type' in contract and isinstance(contract['type'],str):
            bad.extend(issues(contract['type'],value,root,prefix))
            if 'enum' in contract and value not in contract['enum']:
                bad.append(prefix+' outside enum')
            if isinstance(value,list) and 'items' in contract:
                for i,item in enumerate(value):
                    bad.extend(issues(contract['items'],item,root,f'{prefix}[{i}]'))
            if not any(k in contract for k in ('properties','required','required_fields')):
                return bad
        if not isinstance(value,dict): return [prefix+' expected object']
        for k in contract.get('required_fields',contract.get('required',[])):
            name=k.get('name') if isinstance(k,dict) else k
            if not isinstance(name,str) or get(value,name) in (None,''):
                bad.append(prefix+'.'+str(name)+' missing')
            elif isinstance(k,dict): bad.extend(issues(k,get(value,name),root,prefix+'.'+name))
        schema='properties' in contract
        for name,spec in contract.get('properties',contract).items():
            if not schema and name in ('required','required_fields','type','description','$schema'): continue
            if name not in value:
                if not schema: bad.append(prefix+'.'+name+' missing')
            else:
                bad.extend(issues(spec,value[name],root,prefix+'.'+name))
    elif isinstance(contract,list):
        if not isinstance(value,list): return [prefix+' expected list']
        for spec in contract:
            if isinstance(spec,str) and '.' in spec:
                if spec not in value or not under(root,spec).is_file(): bad.append(prefix+' missing file '+spec)
            elif isinstance(spec,dict):
                for i,item in enumerate(value): bad.extend(issues(spec,item,root,f'{prefix}[{i}]'))
    elif isinstance(contract,str):
        types={'string':str,'number':(float,int),'integer':int,'boolean':bool,'array':list,'object':dict,'null':type(None)}
        t=contract.split(' ')[0]
        if t in types and not (value is None and 'or null' in contract):
            if not isinstance(value,types[t]) or (type(value)==bool and t in ('integer','number')):
                bad.append(prefix+' expected '+t)
        elif '|' in contract and value not in contract.split('|'): bad.append(prefix+' invalid choice')
        elif contract.endswith(('.csv','.tsv','.md','.json','.jsonl','.py','.png','.svg','.pdf')):
            if value!=contract or not under(root,contract).is_file(): bad.append(prefix+' missing '+contract)
    return bad


def inspect(case,root):
    result=load(root/'result.json')
    require(result['case_id']==case['case_id'],'case id mismatch')
    contract=case.get('output_contract')
    if not contract or not isinstance(contract,(dict,list)) or contract=={'required_fields':[]}:
        return ['Missing or unsupported output_contract: manually confirm the task deliverables']
    return issues(contract,result,root)


def verify(out):
    audit=[json.loads(s) for s in (out/'audit.jsonl').read_text(encoding='utf8').splitlines()]
    qc=load(out/'qc.json')
    with (out/'cells.csv').open(encoding='utf8',newline='') as f: cells=list(csv.DictReader(f))
    with (out/'cleaned.csv').open(encoding='utf8',newline='') as f: kept=list(csv.DictReader(f))
    require(len(cells)==len(audit)==qc['cells'],'multiplicity')
    require(kept==[c for c in cells if c['action']=='keep'],'wrong kept set')
    require(len({c['key'] for c in kept})==len(kept),'duplicate business key')
    for c,r in zip(cells,audit):
        for k in ('rid','field','state','action','unit','locator','winner','raw','raw_unit','metric'):
            require(c[k]==r[k],r['locator']+': '+k)
        require(json.loads(c['key'])==r['key'] and r['raw']==r['source_row'][r['field']],r['locator']+': source')
        require(c['value']==(r['candidate'] if r['action']=='keep' else ''), r['locator']+': value')
    require(len(kept)==qc['kept'] and sum(qc['actions'].values())==len(cells),'count mismatch')
    for k,sub in qc['by_metric'].items():
        block=[r for r in audit if r['metric']==k]
        require(len(block)==sub['cells'] and sum(r['missing'] for r in block)==sub['missing'],k+': totals')
        require(sum(c['metric']==k for c in kept)==sub['kept'], k+': survivors')
    result=load(out/'result.json')
    require(result['quality']==qc,'result quality mismatch')
    for entry in result['sources']:
        require(digest(under(out,entry['path']))==entry['sha256'],'snapshot mismatch')
    for name,expected in result['evidence']['sha256'].items():
        require(digest(under(out,name))==expected,'evidence mismatch: '+name)
    return inspect(load(out/'inputs'/'case.json'),out)


def execute(case_path, config, out):
    case=load(case_path)
    require(case.get('case_id') not in ('',None),'missing case_id')
    plan_notes=[]
    if config:
        plan=load(config)
    elif 'plan' in case:
        plan=case['plan']
    else:
        # Platform cases ship a data table plus a dictionary/work order, not our
        # internal plan. Derive one from the real materials instead of crashing.
        plan,plan_notes=derive_plan(case,case_path.parent)
        require(plan is not None,'No plan and no usable dictionary: '+'; '.join(plan_notes))
        if case.get('data') or case.get('dataset') or case.get('table'):
            plan.setdefault('file',case.get('data') or case.get('dataset') or case.get('table'))
    root=case_path.parent
    names=set(plan.get('materials',[]))|{j['file'] for j in plan.get('joins',[])}
    if 'file' in plan: names.add(plan['file'])
    require('records' in plan or 'file' in plan,'No input table')
    paths={'case.json':case_path}
    for name in sorted(names):
        require(not Path(name).is_absolute() and '..' not in Path(name).parts,'relative input paths only')
        if name!='case.json': paths[name]=under(root,name)
    for name,path in paths.items():
        dest=under(out,'inputs/'+name)
        dest.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(path,dest)
    sources=[{'path':'inputs/'+name,'sha256':digest(out/'inputs'/name)} for name in paths]
    dump(out/'plan.json',plan)
    for name in ('ledger.py','run.py'):
        shutil.copyfile(Path(__file__).with_name(name),out/name)
    data=collect(out/'inputs',plan)
    groups=adjudicate(data,plan)
    qc=summarize(data,groups)
    dump(out/'qc.json',qc)
    (out/'audit.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in data),encoding='utf8')
    fields=['rid','field','locator','key','metric','raw','raw_unit','value','unit','state','action','winner']
    export=[dict(r,key=json.dumps(r['key'],ensure_ascii=False),value=r['candidate'] if r['action']=='keep' else '') for r in data]
    csv_out(out/'cells.csv',fields,export)
    csv_out(out/'cleaned.csv',fields,[r for r in export if r['action']=='keep'])
    uncertain=[f"{r['locator']}: {r['state']} / {r['action']}" for r in data if r['action'] in ('conflict','review') or r['state'] in ('warning','unverifiable')]
    for note in plan_notes:
        if note not in uncertain:
            uncertain.append('inferred rule: '+note)
    if not qc['kept']: uncertain.append('No usable measurements; check coverage and dictionary')
    report=['# '+str(case['case_id']),f"{qc['source_rows']} input rows, {qc['cells']} cells, {qc['kept']} retained.",
            'Actions: '+json.dumps(qc['actions'],ensure_ascii=False),
            'Missing / original cells by metric (censoring separate). Conversion counts precede adjudication.',
            '|Metric|Cells|Kept|Missing|Conversions|Ratio conflicts / comparable|','|---|---:|---:|---:|---:|---:|']
    for m,q in qc['by_metric'].items():
        report.append('|'+m.replace('|','\\|')+'|{cells}|{kept}|{missing}|{conversions}|{ratio_conflicts}/{comparable}|'.format(**q))
    report.extend(['','## Limitations','No imputation or population inference. Detailed evidence in audit.jsonl.']+uncertain)
    (out/'report.md').write_text('\n'.join(report)+'\n',encoding='utf8')
    outputs=['cleaned.csv','cells.csv','qc.json','audit.jsonl','report.md','run.py','ledger.py','plan.json']
    statistics=qc_statistics(data,qc)
    data_quality=qc_quality(data,qc)
    charts=[]
    try:
        charts=emit_qc_figures(out,data,data_quality)
    except Exception as e:  # noqa: BLE001
        uncertain.append('QC figure rendering skipped: '+type(e).__name__+': '+str(e))
    if charts:
        outputs+= [c['file'] for c in charts]
    # A readable unit-conversion mapping table (forward + inverse for every declared
    # unit). The task asks that conversions be reversible or leave a mapping table.
    try:
        from unit_mapping import write_mapping
        mapping_files=write_mapping(out,plan,digest)
        if mapping_files:
            outputs+= mapping_files
    except Exception as e:  # noqa: BLE001
        uncertain.append('unit mapping table skipped: '+type(e).__name__+': '+str(e))
    evidence={'sha256':{name:digest(out/name) for name in outputs},'audit':'audit.jsonl','rules':'plan.json',
              'figures':charts}
    result=dict(case_id=case['case_id'],status='partial' if uncertain else 'ok',sources=sources,
                evidence=evidence,change_log='audit.jsonl',uncertainty=uncertain,quality=qc,
                statistics=statistics,data_quality=data_quality,
                chart_selection=qc_chart_selection(statistics,data_quality),
                main_result={'primary':'cleaned.csv','cleaned_table':'cleaned.csv','ledger':'cells.csv','report':'report.md'},files=outputs,notes=['Source and candidate values preserved; no imputation.'],
                rendering={'backend':'pillow' if any(c.get('png') for c in charts) else 'svg-only',
                           'ok':bool(charts),'status':'ok' if charts else 'not_attempted',
                           'previews':([c['png'] for c in charts if c.get('png')]
                                       or [c['file'] for c in charts]),
                           'notes':'QC figures (missing-rate and action distribution) rendered as PNG; SVG also written'},
                provenance={'inputs':sources,'python':platform.python_version(),
                            'skill':'research-data-cleaning','version':SKILL_VERSION,
                            'replay':'python -B run.py inputs/case.json --plan plan.json --out replay'})
    def bind(spec):
        if isinstance(spec,dict): return {k:bind(v) for k,v in spec.items()}
        if isinstance(spec,list): return [bind(v) for v in spec]
        if isinstance(spec,str) and spec.startswith('$'):
            v=get(result,spec[1:]); require(v is not None,'Unresolved mapping '+spec); return v
        return spec
    for name,spec in plan.get('bindings',{}).items():
        require(name not in result,'Use a case adapter for reserved field '+name)
        result[name]=bind(spec)
    # The contract coverage must also live inside result.json: an auditor reading only
    # the main result should see which required fields are present/missing, not have to
    # open a separate file. Computed from the contract, never asserted.
    contract=case.get('output_contract')
    required=[]
    if isinstance(contract,dict):
        required=contract.get('required_fields') or contract.get('required') or []
    elif isinstance(contract,list):
        required=contract
    required=[r.get('name') if isinstance(r,dict) else r for r in required]
    required=[r for r in required if isinstance(r,str)]
    # Present means "the field was produced", not "the field is non-empty": an empty
    # uncertainty list is a valid, meaningful result (there is nothing to flag) and must
    # not be reported as a missing contract field.
    present=[f for f in required if f in result and result[f] is not None]
    missing=[f for f in required if f not in present]
    result['contract_coverage']={'checked':bool(contract),'required_fields':required,
                                 'present_fields':present,'missing_fields':missing,
                                 'all_present':bool(contract) and not missing}
    dump(out/'result.json',result)
    bad=verify(out)
    if bad:
        result['status']='partial'
        result['uncertainty'].extend(bad)
        result['contract_coverage']['all_present']=False
        dump(out/'result.json',result)
    dump(out/'contract-check.json',{'checked':bool(contract),'issues':bad,
                                   'required_fields':required,'present_fields':present,
                                   'missing_fields':missing,
                                   'all_present':bool(contract) and not missing and not bad})
    return result


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('case',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--plan',type=Path)
    ap.add_argument('--check',action='store_true',help='check final contract only')
    ap.add_argument('--verify',action='store_true',help='read back ledger artifacts and verify contract')
    args=ap.parse_args()
    try:
        if args.check or args.verify:
            bad=verify(args.out) if args.verify else inspect(load(args.case),args.out)
            print(json.dumps({'issues':bad},ensure_ascii=False)); return int(bool(bad))
        args.out.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.out.parent) as d:
            work=Path(d)
            result=execute(args.case,args.plan,work)
            generated=[p for p in work.rglob('*') if p.is_file()]
            for p in generated:
                dest=under(args.out,p.relative_to(work).as_posix())
                require(not dest.exists() or digest(dest)==digest(p),'Changed output: use a fresh directory')
            for p in sorted(generated,key=lambda p:p==work/'result.json'):
                dest=under(args.out,p.relative_to(work).as_posix())
                if not dest.exists():
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(p,dest)
        print(json.dumps({'status':result['status'],'cells':result['quality']['cells'],'kept':result['quality']['kept'],'issues':verify(args.out)}))
        return int(result['status']!='ok')
    except Exception as e:
        # The platform requires a structured result even when the run cannot complete.
        # Write an honest error result (never a fabricated one) instead of dying silently,
        # so the failure is visible in result.json rather than looking like a missing run.
        print(type(e).__name__+': '+str(e),file=sys.stderr)
        try:
            args.out.mkdir(parents=True,exist_ok=True)
            case={}
            try: case=load(args.case)
            except Exception: pass
            required=[] 
            c=case.get('output_contract')
            if isinstance(c,dict): required=c.get('required_fields') or []
            elif isinstance(c,list): required=c
            err={'case_id':case.get('case_id',''),
                 'status':'error',
                 'error':type(e).__name__+': '+str(e),
                 'uncertainty':[type(e).__name__+': '+str(e)],
                 'sources':[],'evidence':{},'change_log':[],
                 'provenance':{'python':platform.python_version(),'engine':'clean-skill'}}
            for f in required if isinstance(required,list) else []:
                if f not in err:
                    err[f]=None
            (args.out/'result.json').write_text(json.dumps(err,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        except Exception:
            pass
        return 2


if __name__=='__main__':
    sys.exit(main())
