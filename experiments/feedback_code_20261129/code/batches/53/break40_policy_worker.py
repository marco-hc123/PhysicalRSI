"""Break40 policy worker. Its file bridge exposes only public observations."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import time
import traceback

import numpy as np

import teacher_kin as kin
from teacher_functions import world_points
import worker as parent
from shared_io import R as work, write
from policy.control import BasketPrototypes, spans
from policy.control_repair import RollbackRejected, try_move
from policy.motion import arm_path


ROOT = Path(__file__).resolve().parent
ARMS = ("left", "right")


def wait_for_public_state(name, seconds=210):
    path = work/name
    deadline = time.monotonic()+seconds
    while not path.is_file():
        if (work/"policy-error.json").is_file():
            raise RuntimeError("Policy failed while waiting for a native observation")
        if time.monotonic() >= deadline:
            raise TimeoutError(name)
        time.sleep(.005)
    return json.loads(path.read_bytes())


class Session(parent.Session):
    def __init__(self):
        parent.ROOT = ROOT
        parent.native.wait = wait_for_public_state
        super().__init__()
        self.prototypes = BasketPrototypes()
        self.filled_baskets = set()
        self.assignment_indices = {}
        self.review_embedding = None
        self.motion_cleanup_blocked = False

    def add_public_geometry(self, items):
        for item in items:
            cloud = self.point_cloud(item)
            item["seen_as"] = item["category"]
            item["center"] = np.median(cloud[:,:2],axis=0) if cloud is not None else np.asarray(item["p"][:2])
            if self.tier >= 15:
                item["embedding"] = None
                item["geometry"] = spans(cloud) if cloud is not None else None
        if self.tier < 15:
            return
        from PIL import Image
        import torch
        view = self.views["cam_head"]
        height,width = view["depth"].shape
        crops = []
        valid_items = []
        for item in items:
            if item["geometry"] is None:
                continue
            box = self.visual.instances[item["name"]]["box"]
            x0,y0 = np.clip(np.floor(box[:2]).astype(int),[0,0],[width,height])
            x1,y1 = np.clip(np.ceil(box[2:]).astype(int),[0,0],[width,height])
            if x1-x0 < 4 or y1-y0 < 4:
                continue
            yy,xx = np.mgrid[y0:y1,x0:x1]
            pts, good = world_points(view,yy.ravel(),xx.ravel())
            inside = (pts[:,2] > .768) & (pts[:,2] < .92) & (np.linalg.norm(pts[:,:2]-item["center"],axis=1)<.085)
            mask = np.zeros(yy.size,dtype=bool)
            mask[np.flatnonzero(good)[inside]] = True
            if np.count_nonzero(mask) < 5:
                continue
            rgb = view["color"][y0:y1,x0:x1,:3].copy()
            rgb[~mask.reshape(yy.shape)] = (122,116,104)
            crops.append(Image.fromarray(rgb))
            valid_items.append(item)
        if crops:
            reader = self.visual.reader
            inputs = reader.clipproc(images=crops,return_tensors="pt").to("cuda")
            with torch.inference_mode():
                vec = reader.clip.get_image_features(**inputs)
                features = (vec / vec.norm(dim=-1,keepdim=True).clamp_min(1e-12)).detach().cpu().numpy()
            for item, embedding in zip(valid_items,features,strict=True):
                item["embedding"] = embedding

    def seed_prototypes(self, items, assigned, visible):
        for category,index in assigned.items():
            basket = visible.get(index)
            if basket is None:
                continue
            seeds = [item for item in items if item["category"] == category and item.get("embedding") is not None]
            contained = [item for item in seeds if self.inside(item,basket)]
            if contained:
                self.filled_baskets.add(index)
                for seed in contained:
                    self.prototypes.observe(index,seed["name"],seed["embedding"],seed["geometry"])
            elif seeds:
                seed = max(seeds,key=lambda item:item["confidence"])
                if seed["confidence"] >= .25:
                    self.prototypes.observe(index,"seed",seed["embedding"],seed["geometry"])

    def route_items(self, items, assigned):
        for item in items:
            source = item["seen_as"]
            choice, route, factor = self.prototypes.route(source,assigned,item.get("embedding"),
                                                         item.get("geometry"),self.filled_baskets)
            item.update(category=choice, route=route, prototype_score=factor,
                        deferred=route=="defer_possible_contamination")

    def save_assignments(self, visible, assigned, added):
        write(f"assignments-{self.seq}.json",dict(sequence=self.seq,added=added,assignments=assigned,
                                                baskets={i:b["p"][:2] for i,b in visible.items()}))

    def record_prototype(self, category, item, record):
        index = self.assignment_indices.get(category)
        if self.tier < 15 or index is None or record.get("ee_at_basket",0) < .015:
            return
        self.filled_baskets.add(index)
        embedding = record.pop("_wrist_embedding",None)
        if embedding is None:
            embedding = item.get("embedding")
        self.prototypes.observe(index,f"deposit-{record['start_seq']}",embedding,item.get("geometry"))

    def review_destination(self, arm, item, tcp):
        other_objects = [obj for obj in self.visual.instances.values()
                         if obj["category"] != "basket" and obj["name"] != item["name"]]
        isolated = all(np.linalg.norm(np.asarray(obj["xyz"])[:2]-tcp[:2]) > .08 for obj in other_objects)
        if (self.tier == 16 and (item.get("prototype_score") or 0.) >= .86 and isolated
                and item["track"].attempts == 0):
            self.record.update(wrist_review="skipped_high_confidence_isolated")
            return None,False
        if self.tier < 15:
            return self.refine_classification(arm,item,tcp),False

        # Capture the exact embedding used by C12's public wrist review.
        model = self.visual.reader.clip
        original = model.get_image_features
        self.review_embedding = None
        def extract(*args,**kwargs):
            value = original(*args,**kwargs)
            normalized = value / value.norm(dim=-1,keepdim=True).clamp_min(1e-12)
            self.review_embedding = normalized[0].detach().cpu().numpy()
            return value
        model.get_image_features = extract
        try:
            revised = self.refine_classification(arm,item,tcp)
        finally:
            model.get_image_features = original
        source = revised if revised is not None else item["category"]
        embedding = self.review_embedding if self.review_embedding is not None else item.get("embedding")
        choice, route, score = self.prototypes.route(source,self.assignment_indices,embedding,
                                                     item.get("geometry"),self.filled_baskets)
        if route is not None:
            self.record.update(wrist_prototype_route=route,wrist_prototype_score=score)
        if embedding is not None:
            self.record["_wrist_embedding"] = embedding.tolist()
        return choice,route=="defer_possible_contamination"

    def hold(self, phase):
        self.phase = phase
        deadline = time.monotonic()+self.robot.timeout_s
        self.robot.step(self.robot._state(deadline),deadline=deadline)

    def grip(self, phase, arm, value):
        old = self.robot.gripper_steps
        if self.tier == 16 and value == 1:
            self.robot.gripper_steps = 4
        try:
            return super().grip(phase,arm,value)
        finally:
            self.robot.gripper_steps = old

    def move(self, phase, arm, position, quat, slow=False):
        return try_move(self,super().move,phase,arm,position,quat,slow=slow)

    def recover_failed_item(self):
        try:
            super().recover_failed_item()
        except RuntimeError as exc:
            if str(exc) != "Safe source release path rejected":
                raise
            arm = self.record["arm"]
            if self.opening(arm) >= .012:
                self.motion_cleanup_blocked = True
                raise
            link = kin.fk(arm,self.joints(arm))
            if link[2,3] < .96:
                pos = [*link[:2,3], .99]
                if not self.move("recover_empty_raise",arm,pos,kin.quat_wxyz(link[:3,:3])):
                    self.motion_cleanup_blocked = True
                    raise RollbackRejected("Unable to raise verified empty gripper before retreat") from exc
            self.record["empty_recovery"] = {"opening_before":self.opening(arm),"source_recovery_rejected":True}
            self.grip("recover_empty_open",arm,1)
            self.retreat(arm)

    def clean_terminal(self):
        if not self.obs.get("terminal",False) and not self.motion_cleanup_blocked:
            super().clean_terminal()

    def retreat(self, arm):
        return self.retreat_without_capture(arm,self.record)

    def retreat_without_capture(self, arm, record, *, planned=None, step=None, start=None):
        start = self.seq if start is None else start
        overlap = self.seq-start
        if planned is None:
            planned,step = arm_path(self,arm,fast=self.tier==16)
        self.phase = "retreat"
        report = dict(start=start,arm=arm,attempted=True,ok=False,move_steps_planned=len(planned)+overlap,
                      steps=0,max_increment_rad=step,overlap_steps=overlap)
        record["retreat"] = report
        if len(planned)+overlap > 30:
            report["reason"] = "move_budget"
            return
        try:
            for joints in planned:
                self.correct(arm,joints)
            for _ in range(2):
                self.correct(arm,self.initial[arm])
        finally:
            report.update(steps=self.seq-start,end=self.seq,
                          final_err_rad=float(np.max(np.abs(np.asarray(self.joints(arm))-self.initial[arm]))))
            report["ok"] = report["steps"] == report["move_steps_planned"]+2 and report["final_err_rad"] < .08

    def run(self):
        expected = json.loads((ROOT/"freeze.json").read_bytes())["files"][str(self.source)]
        source = self.source.read_bytes()
        if hashlib.sha256(source).hexdigest() != expected:
            raise RuntimeError("Active policy bytes differ from the frozen source")
        scope = {}
        exec(compile(source,str(self.source),"exec"),scope)
        try:
            reason = scope["policy"](self,{})
        except parent.native.Terminal:
            reason = "native_terminal"
        for record in self.records:
            record.pop("_wrist_embedding",None)
        rejection = sum(move["phase"] == "transport" and not move["ok"]
                        for record in self.records for move in record.get("moves",[]))
        write("turn_funnel.json",dict(
            variant=self.v,turns=self.records,attempted_items=len(self.records),active_action_steps=self.seq,
            idle_hold_steps=1100-self.seq if reason != "native_terminal" else 0,
            held_after_lift_items=sum(r["held"] for r in self.records),
            vetoed_empty_transports=sum(r["vetoed"] for r in self.records),
            deposited_items=sum(r["deposited"] for r in self.records),
            transport_rejected_count=rejection,
            bounced_deposit_count=sum(bool(r.get("bounced_or_unsettled")) for r in self.records),
            retained_at_basket_items=sum(r["deposited"] and r.get("ee_at_basket",0)>=.015 for r in self.records),
            prototype_rerouted_count=sum(any(r.get(k) in ("prototype_rerouted","alias_recalled")
                                            for k in ("visual_route","wrist_prototype_route")) for r in self.records),
            overlap_steps=sum(r.get("overlap_steps",0) for r in self.records),stop_reason=reason,
        ))
        write("policy-stop.json",dict(reason=reason,sequence=self.seq,phase=self.phase))
        if reason != "native_terminal":
            write(f"cmd-{self.seq}.json",dict(hold=True,phase="hold",turn=len(self.records)))


if __name__ == "__main__":
    try:
        Session().run()
    except BaseException:
        write("policy-error.json",dict(error=traceback.format_exc()))
        raise
