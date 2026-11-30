"""Coordinate the agreed 431 logical evaluations and retain native, paired evidence."""
import csv,fcntl,getpass,os,signal,statistics,sys,time,traceback
from collections import defaultdict
from pathlib import Path
from native57 import ROOT,read,write,sha
from dispatch import submit,valid,now
from generate import propose,StopGeneration
from verify_code_evolution_chain import audit

def status(phase,**extra):
    ledger=[read(p) for p in (ROOT/'api-ledger').glob('*.json')]
    write(ROOT/'evolution-status.json',dict(phase=phase,updated=now(),pid=os.getpid(),aggregate_runtime_limit=None,logical_budget=431,api_records=len(ledger),budget_used_usd_upper_bound=sum(r['budget_debit_usd'] for r in ledger),**extra))
    print(now(),phase,extra,flush=True)

def gather(names):
    while not all((ROOT/'outcomes'/n).is_file() for n in names):
        if (ROOT/'stop.json').exists():raise RuntimeError('dispatcher stop: '+str(read(ROOT/'stop.json')))
        driver=read(ROOT/'CONTINUATION.json')
        if driver['phase'] in ('TECHNICAL_STOP','CONTROLLED_STOP'):
            raise RuntimeError('native controller stopped: '+str(driver.get('reason')))
        time.sleep(5)
    rows=[read(ROOT/'outcomes'/n) for n in names]
    for r in rows:
        if r['status']=='valid' and not valid(r):raise RuntimeError('native hash mismatch')
    return rows

def stats(rows):
    return (statistics.mean(r['score_100'] for r in rows),sum(r['success'] for r in rows))

def table(name,rows):
    if not rows:return
    dst=ROOT/'summary'/name;dst.parent.mkdir(exist_ok=True)
    tmp=dst.with_suffix('.tmp')
    with tmp.open('w') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    tmp.replace(dst)

def run(key):
    cases=read(ROOT/'phase0/layouts.json');ds=[];pairs=[];reports=[];logical=0
    tasks=read(ROOT/'approved-settings.json')['ordered_tasks']
    for task in tasks:
        parent=ROOT/'parents'/task
        dev=[c for c in cases if c['task']==task and c['cohort']=='dev']
        test=[c for c in cases if c['task']==task and c['cohort']!='dev']
        assert len(dev)==5 and len(test)==(29 if task=='general_pickup' else 15)
        status('PARENT_DEVELOPMENT',task=task,logical_resolved=logical)
        base=gather(submit(task,dev,parent))
        if not all(r['status']=='valid' for r in base):raise RuntimeError('parent development incomplete: '+task)
        logical+=len(dev);champ={c:(parent,base) for c in 'ABC'};history={c:[] for c in 'ABC'}
        for rnd in (1,2):
            group={c:[] for c in 'ABC'}
            for cond in 'ABC':
                src,rows=champ[cond]
                for slot in (1,2):
                    status('GENERATING',task=task,condition=cond,round=rnd,candidate=slot,logical_resolved=logical)
                    dest,ad=propose(key,task,cond,rnd,slot,src,rows,history[cond])
                    names=[]
                    if ad['admitted']:
                        (dest/'admitted.py').write_bytes((dest/'policy.py').read_bytes())
                        names=submit(task,dev,dest)
                    group[cond].append((dest,ad,names))
            # Resolve the full round before reading ranking inputs, so a repaired technical
            # receipt from an earlier slot is seen by selection and by the next-round feedback.
            all_names=list(dict.fromkeys(n for candidates in group.values() for _,_,names in candidates for n in names))
            status('DEVELOPMENT_BATCH',task=task,round=rnd,logical_resolved=logical,unique_pending=sum(not (ROOT/'outcomes'/n).exists() for n in all_names))
            gather(all_names)
            entries={}
            for cond in 'ABC':
                previous,previous_rows=champ[cond];best,best_rows=previous,previous_rows;entries[cond]=[]
                for slot,(dest,ad,names) in enumerate(group[cond],1):
                    status('DEVELOPMENT_EVALUATION',task=task,condition=cond,round=rnd,candidate=slot,logical_resolved=logical)
                    rows=gather(names) if names else []
                    eligible=len(rows)==5 and all(r['status']=='valid' for r in rows)
                    score,wins=stats(rows) if eligible else (None,None)
                    if eligible and not ad.get('no_change') and (score,wins)>stats(best_rows):best,best_rows=dest,rows
                    entries[cond].append((dest,ad,rows))
                    row=dict(task=task,condition=cond,round=rnd,slot=slot,parent=str(previous.relative_to(ROOT)),candidate=str(dest.relative_to(ROOT)),admitted=ad['admitted'],no_change=ad.get('no_change'),valid_receipts=sum(r['status']=='valid' for r in rows),score_100=score,successes=wins,parent_score_100=stats(previous_rows)[0],parent_successes=stats(previous_rows)[1],selected=False)
                    ds.append(row);logical+=5
                    history[cond].append({'round':rnd,'slot':slot,'admitted':ad['admitted'],'no_change':ad.get('no_change'),'development_scores':[r.get('score_100') for r in rows],'successful':[r.get('success') for r in rows]})
                for row in ds[-2:]:row['selected']=row['candidate']==str(best.relative_to(ROOT))
                champ[cond]=(best,best_rows)
            table('dev-evolution-table.csv',ds)
            write(ROOT/'selections'/task/f'round{rnd}.json',{c:{'source':str(src),'sha256':sha(src/'policy.py'),'score_100':stats(rows)[0],'successes':stats(rows)[1]} for c,(src,rows) in champ.items()})
            if task==tasks[0] and rnd==1 and not __import__('verify_code_evolution_chain').audit(task,parent,base,entries,champ):
                raise RuntimeError('G1 verification failed; see stage1-chain-verification.json')
        status('BLIND_EVALUATION',task=task,logical_resolved=logical)
        paths={'P0':parent,**{c:champ[c][0] for c in 'ABC'}}
        # Queue the entire locked split before inspecting any score, adjacent policies for each layout.
        jobs={label:[] for label in paths}
        for case in test:
            for label,path in paths.items():
                jobs[label].extend(submit(task,[case],path))
        rows={label:[] for label in paths}
        for i,c in enumerate(test):
            r={'task':task,'cohort':c['cohort'],'layout':c['index'],'sha256':c['layout_sha256']}
            for k,names in jobs.items():
                v,=gather([names[i]]);rows[k].append(v)
                r[k+'_score']=v.get('score_100');r[k+'_success']=v.get('success');r[k+'_native_sha256']=v.get('native_sha256');r[k+'_status']=v['status']
            pairs.append(r);table('heldout-and-unseen-paired.csv',pairs)
        logical+=4*len(test);table('heldout-and-unseen-paired.csv',pairs)
        for cohort in sorted(set(c['cohort'] for c in test)):
            ix=[i for i,c in enumerate(test) if c['cohort']==cohort]
            res={}
            for label,rs in rows.items():
                paired=[i for i in ix if rs[i]['status']=='valid' and rows['P0'][i]['status']=='valid']
                res[label]={'paired_n':len(paired),'planned_n':len(ix),'mean':statistics.mean(rs[i]['score_100'] for i in paired) if paired else None,'successes':sum(rs[i]['success'] for i in paired),'paired_mean_delta':statistics.mean(rs[i]['score_100']-rows['P0'][i]['score_100'] for i in paired) if paired else None}
            reports.append({'task':task,'cohort':cohort,'outcomes':res})
        write(ROOT/'summary/paired-summary.json',reports)
        request_file = ROOT / 'pause-request.json'
        if request_file.exists() and read(request_file).get('after_task') == task:
            remaining_tasks = tasks[tasks.index(task) + 1:]
            pending = [p.name for p in (ROOT / 'dispatch').iterdir() if not p.name.endswith('.tmp') and not (ROOT / 'outcomes' / p.name).is_file()]
            if pending or any(list((ROOT / 'dispatch').glob(t + '-*')) for t in remaining_tasks):
                raise RuntimeError('unexpected dispatched work beyond requested pause boundary')
            checkpoint = dict(time=now(), reason='user_requested_pause_after_task', completed_task=task,
                              logical_resolved=logical, logical_remaining=431-logical,
                              remaining_tasks=remaining_tasks, stop_before_next_task=True,
                              paired_table=str(ROOT / 'summary/heldout-and-unseen-paired.csv'),
                              paired_summary=str(ROOT / 'summary/paired-summary.json'),
                              development_table=str(ROOT / 'summary/dev-evolution-table.csv'))
            write(ROOT / 'pause-checkpoint.json', checkpoint)
            status('PAUSED_BY_USER', task=task, logical_resolved=logical, remaining_tasks=remaining_tasks)
            if not (ROOT / 'stop.json').exists():
                write(ROOT / 'stop.json', checkpoint)
            return
    assert logical==431,logical
    lines=['# PhysicalRSI 三任务受控代码自进化实验','', '三组均使用同一模型、可编辑策略接口、匹配布局与原生评分。A 只有标量反馈，B 增加公开物理观测，C 再增加关键帧。留出集仅评测父本与三组最终胜者。','', '|任务|集合|策略|配对有效 / 计划|原生均分|成功数|配对父本均分差|','|---|---|---|---:|---:|---:|---:|']
    for rep in reports:
        for k,v in rep['outcomes'].items():
            lines.append(f"|{rep['task']}|{rep['cohort']}|{k}|{v['paired_n']} / {v['planned_n']}|{v['mean']}|{v['successes']}|{v['paired_mean_delta']}|")
    lines+=['','## 开发集代码改进','']
    for t in tasks:
        for c in 'ABC':
            subset=[r for r in ds if r['task']==t and r['condition']==c]
            improves=sum(r['score_100'] is not None and (r['score_100'],r['successes'])>(r['parent_score_100'],r['parent_successes']) for r in subset)
            lines.append(f"- {t} / {c} 的 4 次提案中，准入 {sum(r['admitted'] for r in subset)} 次，无变化 {sum(bool(r['no_change']) for r in subset)} 次，严格优于当轮父本 {improves} 次。")
    (ROOT/'PhysicalRSI_三任务受控代码自进化实验报告.md').write_text('\n'.join(lines)+'\n')
    write(ROOT/'done.json',{'time':now(),'logical_resolved':logical,'reports':reports});status('COMPLETE',logical_resolved=logical)

def main():
    lock=(ROOT/'evolution.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    key=getpass.getpass('API credential (hidden): ')
    if not key.startswith('sk-'):raise ValueError('credential format')
    if os.fork():return
    os.setsid();signal.signal(signal.SIGHUP,signal.SIG_IGN)
    with open(os.devnull,'rb') as dev,open(ROOT/'evolution.log','ab',buffering=0) as log:
        os.dup2(dev.fileno(),0);os.dup2(log.fileno(),1);os.dup2(log.fileno(),2)
    try:run(key)
    except Exception as exc:
        status('STOP',reason=str(exc));traceback.print_exc()
        # Finish native jobs already submitted before releasing this allocation.
        while any(not (ROOT/'outcomes'/p.name).exists() for p in (ROOT/'dispatch').iterdir() if not p.name.endswith('.tmp')):
            if (ROOT/'stop.json').exists() or read(ROOT/'CONTINUATION.json')['phase']=='TECHNICAL_STOP':break
            time.sleep(5)
        write(ROOT/'stop.json',{'coordinator_reason':str(exc),'time':now()})
    finally:lock.close()
if __name__=='__main__':main()

