"""Read-only unique net Git-tree throughput, not canonical task completion."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

SHA = re.compile(r"[0-9a-f]{40}")
MAX_COMMITS = 1000


def _history(repo, head, bound):
    env={"PATH":os.environ.get("PATH",""),"LANG":"C","LC_ALL":"C",
         "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":os.devnull,
         "GIT_TERMINAL_PROMPT":"0","GIT_OPTIONAL_LOCKS":"0"}
    try:
        result=subprocess.run(["git","--no-pager","--no-replace-objects","log",
            "--first-parent","--no-decorate","--no-show-signature",
            "--format=%H %T %P","-n",str(bound+1),head,"--"],
            cwd=repo,env=env,capture_output=True,text=True,timeout=30)
    except (OSError,subprocess.SubprocessError) as e:
        raise ValueError("history_unavailable") from e
    if result.returncode or len(result.stdout)>512000:
        raise ValueError("history_unavailable")
    rows=[]
    for raw in result.stdout.splitlines():
        fields=raw.split()
        if len(fields)<2 or any(not SHA.fullmatch(x) for x in fields):
            raise ValueError("invalid_history")
        commit,tree,*parents=fields
        rows.append((commit,tree,parents))
    if not rows or rows[0][0]!=head or len({r[0] for r in rows})!=len(rows):
        raise ValueError("invalid_history")
    return rows


def report(repo, base, head, *, max_commits=MAX_COMMITS):
    if (type(base) is not str or not SHA.fullmatch(base) or
            type(head) is not str or not SHA.fullmatch(head) or
            type(max_commits) is not int or not 1<=max_commits<=MAX_COMMITS):
        raise ValueError("exact_sha_and_bounded_range_required")
    repo=Path(repo).resolve(strict=True)
    history=_history(repo,head,max_commits)
    index=next((i for i,row in enumerate(history) if row[0]==base),None)
    if index is None:
        raise ValueError("base_not_on_bounded_first_parent_chain")
    chain=history[:index+1]
    for current,parent in zip(chain,chain[1:]):
        if not current[2] or current[2][0]!=parent[0]:
            raise ValueError("first_parent_chain_mismatch")
    previous_tree=chain[-1][1]
    seen={previous_tree}
    rows=[]
    for commit,tree,parents in reversed(chain[:-1]):
        if tree==previous_tree:
            kind="no_net_content"
        elif tree in seen:
            kind="revisited_tree"
        else:
            kind="new_tree"
        rows.append({"commit":commit,"tree":tree,"merge":len(parents)>1,"kind":kind})
        seen.add(tree);previous_tree=tree
    counts={k:sum(r["kind"]==k for r in rows) for k in ("no_net_content","revisited_tree","new_tree")}
    return {"base":base,"head":head,"total_first_parent_commits":len(rows),
            "merge_commits":sum(r["merge"] for r in rows),
            "no_net_content_commits":counts["no_net_content"],
            "revisited_tree_commits":counts["revisited_tree"],
            "new_tree_commits":counts["new_tree"],
            "content_changing_commits":counts["revisited_tree"]+counts["new_tree"],
            "basis":"exact_first_parent_tree_identity_within_bounded_range",
            "rows":rows,"canonical_completion_verified":False,
            "tests_or_review_verified":False,"merge_authorized":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo",type=Path,required=True)
    p.add_argument("--base",required=True);p.add_argument("--head",required=True)
    p.add_argument("--max-commits",type=int,default=MAX_COMMITS)
    args=p.parse_args()
    try:result=report(args.repo,args.base,args.head,max_commits=args.max_commits)
    except (ValueError,OSError):p.exit(2,"invalid or unavailable bounded history\n")
    print(json.dumps(result,sort_keys=True));return 0

if __name__=="__main__":raise SystemExit(main())
