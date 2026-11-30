"""Create one real model proposal, reserving its worst-case charge before submission."""
import base64, collections, hashlib, http.client, json, os, socket, ssl, time
from datetime import datetime
from pathlib import Path
from generation_guard import feedback,identity,redact
from native57 import ROOT, read,sha,write
from dispatch import ident
from response_transport import terminal_response,retain_unknown

DOC="""Write a complete executable Python module with def policy(robot, memory). You can write new policy logic, helper functions and use math, numpy, collections, itertools, typing and dataclasses. Private attributes, external I/O, introspection, command execution and simulator truth are unavailable. The body and its helpers are editable equally across conditions. All motion is simulated. Public APIs: robot.instruction() returns text. robot.observe_3d(reobserve=False) -> {'instances': list of {name,category,p,cloud,box and optional confidence,d,radius}, 'state': {left_arm_joint_state,right_arm_joint_state,left_ee_joint_state,right_ee_joint_state,initial}, 'z_table': float}. cloud is a list of world XYZ in meters, quaternion order wxyz; instances may be absent. robot.observe_wrist(arm) -> cloud,mean_rgb,intrinsic_matrix,extrinsic_matrix. robot.check_ik(arm,pos,quat) returns feasibility without action. Optional details=True returns {ok,length,end} for a collision-aware route; start= joint vector for a different planning start; kinematic=True and details=True returns {ok,joint_cost}. robot.move(phase,arm,pos,quat,slow=False) -> bool, position is world link6 position; robot.preclose_servo(arm,pos,quat,max_steps=6), robot.gripper(arm,cmd) 0 close/1 open; robot.steady_close(arm); robot.opening(arm)->float; robot.retreat_home(arm)->bool; robot.step_joint_delta(arm,joints) uses a 6-element relative change, maximum abs .25 rad; robot.remaining_steps(). Native terminal ends policy execution automatically. No persistent Python state across layouts. Preserve privacy of development evidence; see only the feedback supplied here. You may retain an unchanged policy if supported by the evidence. Return only a JSON object with rationale, evidence_refs (list), memory (dict), and policy_source (complete executable source). Use native evaluation as the objective."""
OBJECTIVE={'classify_objects':'Sort the requested objects by category into baskets and finish the native task within 1100 actions.','stack_bowls':'Stack three upright bowls in a single tower and return the open arms within 800 actions.','general_pickup':'Lift the instruction-specified object by at least 10 cm, within 200 actions.'}
def public_feedback(outcome,cond):
    if outcome['case']['cohort']!='dev' or outcome['status']!='valid':raise ValueError('feedback requires a valid development outcome')
    folder=Path(outcome['work']);p=read(folder/'policy-stop.json')
    events=read(folder/'public-events.json')
    # Compress repeated sensor events deterministically; retain explicit counts and sampled trajectories.
    action=[e for e in events if e.get('stage')!='perception']
    vision=[e for e in events if e.get('stage')=='perception']
    def evenly(seq,n):
        return [seq[i*(len(seq)-1)//(n-1)] for i in range(n)] if len(seq)>n else seq
    case={'cohort':'dev','instruction':p['instruction'],'steps_used':outcome['steps'],'step_limit':{'classify_objects':1100,'stack_bowls':800,'general_pickup':200}[outcome['task']],'exit_status':p['reason'],'score_100':outcome['score_100'],'success':outcome['success'],'public_events':evenly(vision,18)+evenly(action,50),'public_montage_sha256':sha(folder/'public-montage.jpg')}
    data=feedback(case,cond)
    if cond!='A':
        stats=collections.Counter((e.get('stage'),str(e.get('move_accepted',e.get('ik_accepted','observed')))) for e in events)
        data['event_counts']=[{'stage':k[0],'result':k[1],'count':n} for k,n in sorted(stats.items())]
    return data
class StopGeneration(Exception):pass
def connection():
    # TLS always verifies api.openai.com, including when using the private SSH forwarding socket.
    for port in (34666,34665,None):
        try:
            target=('127.0.0.1',port) if port else ('api.openai.com',443)
            s=socket.create_connection(target,timeout=8)
            conn=http.client.HTTPSConnection('api.openai.com',timeout=900)
            conn.sock=ssl.create_default_context().wrap_socket(s,server_hostname='api.openai.com')
            conn.sock.settimeout(900);return conn
        except OSError:pass
    return None
def propose(key,task,cond,rnd,slot,parent,results,history):
    tag=f'{task}-{cond}-r{rnd}-c{slot}';ledger=ROOT/'api-ledger'/(tag+'.json')
    dest=ROOT/'candidates'/task/cond/f'round{rnd}'/f'cand{slot}';dest.mkdir(parents=True,exist_ok=True)
    src=(parent/'policy.py').read_text();mem=read(parent/'memory.json')
    summaries=[public_feedback(row,cond) for row in results]
    pack={'response_format':'Return the complete policy proposal as a JSON object.','objective':OBJECTIVE[task],'condition':cond,'round':rnd,'candidate':slot,'parent_source':src,'parent_memory':mem,'development_evidence':summaries,'previous_development_comparisons':history}
    content=[{'type':'input_text','text':json.dumps(pack,ensure_ascii=False,separators=(',',':'))}]
    stored=[dict(content[0])]
    if cond=='C':
        for row,summ in zip(results,summaries):
            im=Path(row['work'])/'public-montage.jpg';assert sha(im)==summ['frame_sha256']
            content.append({'type':'input_image','image_url':'data:image/jpeg;base64,'+base64.b64encode(im.read_bytes()).decode(),'detail':'high'})
            stored.append({'type':'input_image','public_image_sha256':sha(im),'path':str(im),'detail':'high'})
    limit=11500
    body={'model':'gpt-6.2-astra','reasoning':{'effort':'high'},'store':False,'service_tier':'default','instructions':DOC,'input':[{'role':'user','content':content}],'max_output_tokens':limit,'text':{'format':{'type':'json_object'}}}
    summarybody={**body,'input':[{'role':'user','content':stored}]}
    write(dest/'request.json',summarybody);write(dest/'feedback.json',summaries)
    # UTF-8 bytes bound text tokens. Allow 8000 tokens per 768px image, fixed request overhead,
    # and charge even cache writes at the maximum standard short-context rate. Includes reasoning output.
    bound=len((DOC+content[0]['text']).encode())+2000+8000*(len(content)-1)
    if bound>260000:raise StopGeneration('prompt reservation above short-context threshold')
    reserve=(bound*20+limit*40)/1e6
    if ledger.is_file() and read(ledger).get('unavailable') and not (ROOT/'selections'/task/f'round{rnd}.json').is_file():
        prior=[read(p) for p in (ROOT/'api-ledger').glob('transport-unknown-'+tag+'-*.json')]
        if prior and not any(r.get('delivery_mode')=='http2' for r in prior):
            # A technical placeholder has no code or visible output. Recover only before this round is locked.
            rec=read(ledger)
            if rec['request_sha256']!=sha(dest/'request.json'):raise StopGeneration('frozen request differs on recovery: '+tag)
            old=dest/'before-http2-recovery';old.mkdir(exist_ok=True)
            for name in ('response.json','admission.json'):
                if (dest/name).exists():(dest/name).replace(old/name)
            ledger.rename(old/'unavailable-ledger.json')
    if ledger.exists():
        rec=read(ledger)
        if rec.get('request_sha256')!=sha(dest/'request.json'):raise StopGeneration('frozen request differs on resume: '+tag)
        if not (dest/'response.json').is_file():raise StopGeneration('unresolved previous submission '+tag)
        data=read(dest/'response.json')
        if rec.get('unavailable'):
            return dest,read(dest/'admission.json')
    else:
        spent=sum(read(p)['budget_debit_usd'] for p in (ROOT/'api-ledger').glob('*.json'))
        if spent+reserve>60:raise StopGeneration('next request would exceed USD 60 reservation')
        conn=connection()
        while conn is None:
            write(ROOT/'api-transport-wait.json',{'time':datetime.now().astimezone().isoformat(),'unsubmitted':tag});time.sleep(30);conn=connection()
        rec={'tag':tag,'reserved_usd':reserve,'budget_debit_usd':reserve,'submitted':True,'request_sha256':sha(dest/'request.json'),'input_bound_tokens':bound}
        write(ledger,rec)
        try:
            previous=list((ROOT/'api-ledger').glob('transport-unknown-'+tag+'-*.json'))
            if previous:
                from http2_delivery import send
                port=conn.sock.getpeername()[1]
                if port in (34666,34665):
                    conn.close();rec['delivery_mode']='http2';write(ledger,rec)
                    data=send(key,body,ledger,rec,port)
                else:
                    conn.request('POST','/v1/responses',json.dumps({**body,'stream':True}).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
                    data=terminal_response(conn.getresponse(),ledger,rec)
            else:
                conn.request('POST','/v1/responses',json.dumps({**body,'stream':True}).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
                data=terminal_response(conn.getresponse(),ledger,rec)
            rec['response_id']=data.get('id')
        except (OSError,ValueError,http.client.HTTPException) as exc:
            rec['transport_error']=type(exc).__name__;retain_unknown(ledger,rec)
            conn.close()
            prior=list((ROOT/'api-ledger').glob('transport-unknown-'+tag+'-*.json'))
            if len(prior)>=2:
                # Keep the unmatched logical candidate explicit; no additional selection option or inference.
                write(ledger,{'tag':tag,'unavailable':True,'budget_debit_usd':0,'request_sha256':sha(dest/'request.json'),'submitted':False})
                write(dest/'response.json',{'status':'transport_missing','output':[],'error':{'message':'no terminal response after transport recovery'}})
                row={'admitted':False,'reason':'transport_missing; no scored candidate'};write(dest/'admission.json',row);return dest,row
            time.sleep(30)
            return propose(key,task,cond,rnd,slot,parent,results,history)
        finally:conn.close()
        # Retain the response, including exact returned model, but strip any credential-like material.
        safe=json.loads(redact(json.dumps(data)));write(dest/'response.json',safe);data=safe
        usage=data.get('usage') or {};rec['usage']=usage
        if 'input_tokens' in usage and 'output_tokens' in usage:
            rec['budget_debit_usd']=max(0,(usage['input_tokens']*20+usage['output_tokens']*40)/1e6)
        elif rec['http'] in (401,403,404,429):rec['budget_debit_usd']=0
        write(ledger,rec)
    err=data.get('error') or {}
    if rec.get('http')==429 and err.get('code') in ('rate_limit_exceeded','rate_limit_reached'):
        attempts=dest/'unbilled-rate-limits';attempts.mkdir(exist_ok=True)
        seq=len(list(attempts.glob('*.json')))+1
        write(attempts/f'{seq}.json',{'receipt':rec,'response':data})
        (dest/'response.json').unlink();ledger.unlink()
        time.sleep(min(300,30*seq))
        return propose(key,task,cond,rnd,slot,parent,results,history)
    if rec.get('http') in (401,403,404,429):
        raise StopGeneration('API '+str(rec['http'])+' '+str((data.get('error') or {}).get('code')))
    if rec.get('http')!=200:raise StopGeneration('upstream API rejected request: '+str(rec.get('http'))+' '+str((data.get('error') or {}).get('message'))[:300])
    response=''.join(c.get('text','') for item in data.get('output',[]) for c in item.get('content',[]) if c.get('type')=='output_text')
    try:
        if rec.get('http')!=200 or data.get('status')!='completed':raise ValueError('response incomplete')
        out=json.loads(response); proposed=out['policy_source']; memory=out['memory']
        if not isinstance(proposed,str) or not isinstance(memory,dict) or not isinstance(out['rationale'],str) or not isinstance(out['evidence_refs'],list) or not all(isinstance(ref,str) for ref in out['evidence_refs']):raise ValueError('response schema')
        (dest/'proposed.py').write_text(proposed); canon=identity(proposed)
        (dest/'policy.py').write_text(proposed);write(dest/'memory.json',memory)
        import difflib
        (dest/'diff_vs_parent.patch').write_text(''.join(difflib.unified_diff(src.splitlines(True),proposed.splitlines(True),fromfile='parent',tofile='candidate')))
        row={'admitted':True,'canonical_ast_sha256':canon,'source_sha256':sha(dest/'policy.py'),'memory_sha256':sha(dest/'memory.json'),'no_change':ident(dest/'policy.py',dest/'memory.json')==ident(parent/'policy.py',parent/'memory.json'),'rationale':out['rationale'],'evidence_refs':out['evidence_refs']}
    except (KeyError,TypeError,ValueError,SyntaxError) as exc:
        row={'admitted':False,'reason':str(exc)[:500]}
    write(dest/'admission.json',row);return dest,row

