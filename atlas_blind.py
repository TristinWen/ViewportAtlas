"""Split a private, project-held-out review from the local answer key."""

from collections import defaultdict
import json
from pathlib import Path
import secrets

from atlas_focus import read
from atlas_privacy import image_crop, masks, rectangle, rule_name, safe_archive, screen
from frame_cache import key
from project_rules import save


def blind(output,destination,holdout=None,images=False,mask_file=None):
    groups=read(output/"groups.json",[])
    rows=read(output/"suite.json",[])
    projects={key(row.get("projectId") or str(output))[:16] for row in rows}
    if len(projects)!=1:
        raise ValueError("Blind batches must contain exactly one project")
    project=projects.pop()
    if holdout and holdout!=project:
        raise ValueError("Select the entire held-out project")
    rules=masks(mask_file,rows)
    controls=defaultdict(list)
    candidates=[]
    known={(item["case"],item["size"],item["path"]) for item in read(output/"issues.json",[])}
    groups_by_frame=defaultdict(list)
    for g in groups:
        groups_by_frame[g["case"],g.get("worstSize",g["sizes"][0])].append(g)
    for row in rows:
        size=screen(f"{row['width']}x{row['height']}")
        folder=output/row["case"]/size
        if folder.resolve()!=folder or not folder.is_relative_to(output):
            raise ValueError("Invalid blind sample directory")
        nodes=read(folder/"offline.json")["nodes"]
        lookup={n["path"]:n for n in nodes}
        for group in groups_by_frame[row["case"],size]:
            node=lookup.get(group["path"],group)
            candidates.append((row,folder,node,rule_name(group["kind"]),True))
        for node in nodes:
            if ((row["case"],size,node["path"]) in known or not node.get("graphic")
                    or node.get("hidden") or min(node["rect"][2:])<=0):
                continue
            controls[node["graphic"]].append((row,folder,node))
    if len(candidates)!=len(groups):
        raise ValueError("Stale review groups")
    # Sample independently from nodes with no alert. Include explicit negative
    # review opportunities even when the detector emitted no positive groups.
    source=secrets.SystemRandom()
    for values in controls.values():
        source.shuffle(values)
    for _,_,node,kind,_ in candidates.copy():
        peers=controls[node.get("graphic")]
        if peers:
            candidates.append((*peers.pop(),kind,False))
    if not groups:
        for peers in controls.values():
            candidates.extend((*peer,"bounds",False) for peer in peers[:16])
    if not candidates:
        raise ValueError("No reviewable samples")
    source.shuffle(candidates)
    batch=secrets.token_hex(12)
    truth={}
    items=[]
    with safe_archive(destination) as archive:
        for row,folder,node,kind,detected in candidates:
            uid=secrets.token_hex(10)
            truth[uid]=dict(detected=detected,kind=kind,project=project)
            item=dict(id=uid,kind=kind,size=[row["width"],row["height"]],
                      rect=rectangle(node["rect"]),verdict=None,reason="")
            if images and not row.get("geometryOnly"):
                pixels=image_crop(folder,row,node["rect"],read(folder/"offline.json")["nodes"],rules)
                if pixels:
                    item["image"]=f"review/{uid}.png"
                    archive.writestr(item["image"],pixels)
            items.append(item)
        sheet=dict(batch=batch,reviewerType=None,items=items,
                   instructions="Set reviewerType to human or assisted. Mark each rule violation confirmed, expected or unknown, and explain the decision.")
        archive.writestr("review.json",json.dumps(sheet,separators=(",",":")))
    save(output/"blind-key.json",dict(project=project,batch=batch,truth=truth,
                                     priorLabels=(output/"feedback.json").exists()))
    return dict(project=project,batch=batch,count=len(items),path=str(destination),status="awaiting-review")


def grade(output,destination,holdout=None):
    if not destination:
        raise ValueError("Provide the completed review.json via --destination")
    data=read(Path(destination))
    answer=read(output/"blind-key.json")
    if not data or not answer or data.get("batch")!=answer["batch"] or (holdout and answer["project"]!=holdout):
        raise ValueError("Mismatched blind batch or holdout")
    if data.get("reviewerType") not in ("human","assisted"):
        raise ValueError("Identify human or assisted review")
    from atlas_feedback import score
    labels=[]
    seen=set()
    for item in data["items"]:
        uid=item.get("id")
        if uid not in answer["truth"] or uid in seen:
            raise ValueError("Unknown or repeated blind sample")
        seen.add(uid)
        record=answer["truth"][uid]
        if item.get("kind")!=record["kind"]:
            raise ValueError("Rule changed after review")
        verdict=item.get("verdict")
        if verdict is None:
            continue
        if verdict not in ("confirmed","expected","unknown") or not str(item.get("reason") or "").strip():
            raise ValueError("A review needs a verdict and reason")
        labels.append(dict(record,verdict=verdict))
    result=score(labels,answer["project"])
    result.update(reviewerType=data["reviewerType"],reviewed=len(labels),
                  pending=len(answer["truth"])-len(labels),priorLabels=answer["priorLabels"],
                  source="self-declared",independentReviewVerified=False)
    save(output/"blind-score.json",result)
    return result
