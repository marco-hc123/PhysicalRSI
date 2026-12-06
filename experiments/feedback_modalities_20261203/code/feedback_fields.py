import ast
import hashlib
import json
import re

TOKEN = re.compile(r"sk-[A-Za-z0-9._~-]+")
def redact(s): return TOKEN.sub("[REDACTED]", s)
def identity(source):
    tree=ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node,(ast.Import,ast.ImportFrom)):
            names=[a.name for a in node.names] if isinstance(node,ast.Import) else [node.module]
            if any(n not in {'math','numpy','collections','itertools','typing','dataclasses'} for n in names) or getattr(node,'level',0):
                raise ValueError('import')
            if any(a.name.startswith('_') or a.name=='*' for a in node.names):raise ValueError('private import')
        if isinstance(node,ast.Attribute) and (node.attr.startswith('_') or node.attr in {
            'load','save','savez','savez_compressed','loadtxt','savetxt','genfromtxt','fromfile','tofile','memmap','ctypes','ctypeslib','lib','f2py','testing','recfromcsv','dump','dumps','get_include','show_config','source','format','format_map','to_pickle'}):raise ValueError('attribute')
        if isinstance(node,ast.Name) and (node.id.startswith('__') or node.id in {'open','exec','eval','compile','input','breakpoint','getattr','setattr','delattr','globals','locals','vars','dir','help','type','object','super','memoryview','__import__'}): raise ValueError('name')
    entry=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='policy']
    if len(entry)!=1 or [a.arg for a in entry[0].args.args]!=['robot','memory']:raise ValueError('entry')
    compile(tree,'<candidate>','exec')
    return hashlib.sha256(ast.dump(tree,include_attributes=False).encode()).hexdigest()
SCALAR=('instruction','steps_used','step_limit','exit_status','score_100','success')
FUNNEL=('point_count','span_xyz','target_xyz','arm','stage','ik_accepted','move_accepted','preclose_residual','ee_before_lift','ee_after_lift','ee_at_release','visible_outside_after_retreat')
def feedback(case,condition):
    if case.get('cohort')!='dev' or condition not in ('A','B','C','D'):raise ValueError('scope')
    row={k:case[k] for k in SCALAR}
    if condition in ('B','C'):row['public_events']=[{k:e[k] for k in FUNNEL if k in e} for e in case['public_events']]
    if condition in ('C','D'):row['frame_sha256']=case['public_montage_sha256']
    return row
