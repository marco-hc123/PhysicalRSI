"""Public camera IPC and stable local DINO cascade for P10–P14."""
import time

import numpy as np
from PIL import Image

from pickup_modules_exp import views_from, extract
from teacher_functions import voxel_downsample_3d, world_points

def live_views(work, sequence):
    (work / f'sense-{sequence}.req').touch()
    path = work / f'frame-{sequence}.npz'
    end = time.monotonic()+120
    while not path.is_file():
        if time.monotonic() >= end:
            raise TimeoutError(str(path))
        time.sleep(.02)
    views = views_from(path)
    for view in views.values():
        assert view['color'].shape == (*view['depth'].shape,3)
        assert np.any(np.isfinite(view['depth']) & (view['depth'] > 0))
        assert view['intrinsic_matrix'].shape == (3,3) and view['extrinsic_matrix'].shape == (4,4)
        assert np.isfinite(view['intrinsic_matrix']).all() and np.isfinite(view['extrinsic_matrix']).all()
    return views

class Cascade:
    def __init__(self, sam, checkpoint):
        self.sam = sam
        self.checkpoint = checkpoint
        self.proc = None

    def __call__(self, views, prompt, table=.765):
        cloud, evidence = extract(views, self.sam, prompt, f8=True)
        if cloud is not None and len(cloud) >= 25:
            return cloud, {'detector':'sam3', 'views':evidence, 'points':len(cloud)}
        import torch
        from transformers import AutoProcessor, AutoModelForZeroShotObjectDetection
        if self.proc is None:
            self.proc = AutoProcessor.from_pretrained(self.checkpoint, local_files_only=True)
            self.net = AutoModelForZeroShotObjectDetection.from_pretrained(self.checkpoint, local_files_only=True).to('cuda').eval()
        output, detections = [], []
        for camera, view in views.items():
            height,width=view['depth'].shape
            raw = self.proc(images=Image.fromarray(view['color']), text=prompt.strip('.')+'.', return_tensors='pt').to('cuda')
            with torch.inference_mode():
                preds=self.net(**raw)
            heads=self.proc.post_process_grounded_object_detection(preds, raw.input_ids, threshold=.18, text_threshold=.18,
                                                                  target_sizes=[(height,width)])[0]
            if not len(heads['scores']):
                continue
            best=int(heads['scores'].argmax())
            box=heads['boxes'][best].detach().cpu().numpy()
            x0,y0=np.maximum(np.floor(box[:2]).astype(int),0)
            x1,y1=np.minimum(np.ceil(box[2:]).astype(int),[width,height])
            if x1<=x0 or y1<=y0:
                continue
            rows,cols=np.mgrid[y0:y1,x0:x1]
            xyz,_=world_points(view,rows.ravel(),cols.ravel())
            xyz=xyz[(xyz[:,2]>table+.004)&(xyz[:,2]<table+.20)&(abs(xyz[:,0])<.6)&(xyz[:,1]>-.5)&(xyz[:,1]<.3)]
            detections.append({'camera':camera, 'box':box.tolist(), 'score':float(heads['scores'][best]), 'points':len(xyz)})
            if len(xyz):
                output.append(xyz)
        merged=voxel_downsample_3d(np.concatenate(output)) if output else None
        return merged, {'detector':'grounding_dino','views':detections,'sam3':evidence,'points':0 if merged is None else len(merged)}

def local_table(views, center):
    pooled=[]
    for view in views.values():
        rows,cols=np.mgrid[0:view['depth'].shape[0]:3,0:view['depth'].shape[1]:3]
        xyz,_=world_points(view,rows.ravel(),cols.ravel())
        radius=np.linalg.norm(xyz[:,:2]-center[:2],axis=1)
        height=xyz[(radius>=.08)&(radius<=.16)&(xyz[:,2]>.735)&(xyz[:,2]<.80),2]
        if len(height):
            pooled.append(height)
    return float(np.clip(np.percentile(np.concatenate(pooled),15),.758,.774)) if pooled else .765
