"""CLI: all external transmissions and final compilation are explicit."""
from __future__ import annotations
import argparse, json, os, sys
from pathlib import Path
from .util import KGECError, load, save, digest
from .graph import Graph, ingest, verify_source
from .providers import Replay, CompatibleChat, suggest_annotations
from .compiler import plan, approvals_for, compile_document, validate_plan
from .voice import build_profile, rating_summary, learn_preferences, attach_preferences
from .evaluate import compare_measurements, blind_pairs, mutations
from .pangram import Pangram, lock_text, review_queue

def main(argv=None):
    p=argparse.ArgumentParser(prog="kgec",description="Review-gated knowledge graph editing compiler")
    sub=p.add_subparsers(dest="cmd",required=True)
    def cmd(n,*args):
        q=sub.add_parser(n)
        for a in args:q.add_argument(a)
        return q
    q=cmd("ingest","source","graph");q.add_argument("--annotations")
    cmd("profile","corpus","profile")
    q=cmd("suggest-annotations","source","suggestions");q.add_argument("--span",action="append",required=True);q.add_argument("--allow-model-upload",action="store_true")
    q=cmd("plan","source","graph","plan");q.add_argument("--replay");q.add_argument("--model",action="store_true");q.add_argument("--profile");q.add_argument("--memory");q.add_argument("--allow-model-upload",action="store_true");q.add_argument("--semantic-screen",action="store_true");q.add_argument("--max-spans",type=int,default=1000)
    q=cmd("review","plan","reviews");q.add_argument("--role",choices=["author","technical"],required=True);q.add_argument("--reviewer",required=True);q.add_argument("--span",action="append",required=True);q.add_argument("--decision",choices=["approve","reject"],default="approve");q.add_argument("--preference")
    q=cmd("compile","source","graph","plan","output");q.add_argument("--reviews");q.add_argument("--preview",action="store_true");q.add_argument("--report",required=True)
    q=cmd("lock","source","graph","plan","manifest");q.add_argument("--variant",choices=["source","candidate"],required=True)
    q=cmd("pangram","manifest","report");q.add_argument("--allow-pangram-upload",action="store_true");q.add_argument("--model",default="default")
    cmd("ratings","ratings","summary")
    cmd("learn","plan","reviews","memory")
    cmd("mutations","report")
    cmd("blind","graph","plan","pairs","key")
    cmd("compare","source_report","candidate_report","source_manifest","candidate_manifest","comparison")
    args=p.parse_args(argv)
    try:
      if args.cmd=="ingest":save(args.graph,ingest(args.source,load(args.annotations) if args.annotations else None).raw)
      elif args.cmd=="profile":save(args.profile,build_profile(load(args.corpus)))
      elif args.cmd=="suggest-annotations":save(args.suggestions,suggest_annotations(CompatibleChat.from_env(args.allow_model_upload),ingest(args.source),args.span))
      elif args.cmd=="plan":
        if bool(args.replay)==bool(args.model):raise KGECError("Choose exactly one of --replay and --model")
        g=Graph.read(args.graph)
        provider=Replay(load(args.replay)) if args.replay else CompatibleChat.from_env(args.allow_model_upload)
        reviewer=CompatibleChat.from_env(args.allow_model_upload) if args.semantic_screen else None
        profile=load(args.profile) if args.profile else {}
        if args.memory:profile=attach_preferences(profile,load(args.memory))
        data=plan(g,args.source,provider,profile,reviewer,args.max_spans)
        save(args.plan,data);print(f"{len(data['patches'])} patches pending human review")
      elif args.cmd=="review":
        data=load(args.plan);existing=load(args.reviews) if Path(args.reviews).exists() else []
        records=approvals_for(data,args.reviewer,args.role,args.span,args.decision)
        if args.preference:
            if args.role!="author" or args.decision!="approve":raise KGECError("Only approved author feedback can be learned")
            for r in records:r["preference"]=args.preference
        save(args.reviews,existing+records)
      elif args.cmd=="compile":
        result=compile_document(Graph.read(args.graph),args.source,load(args.plan),args.output,load(args.reviews) if args.reviews else [],args.preview,os.environ.get("KGEC_FONT_DIR"))
        save(args.report,result);print(result["status"],result["sha256"])
      elif args.cmd=="lock":
        g=Graph.read(args.graph);patches=validate_plan(g,args.source,load(args.plan))
        locked=lock_text([(s["id"],patches[s["id"]]["text"] if args.variant=="candidate" and s["id"] in patches else s["text"]) for s in g.spans])
        locked.update({"variant":args.variant,"source_sha256":g.raw["source_sha256"]});save(args.manifest,locked)
      elif args.cmd=="pangram":
        if Path(args.report).exists():raise KGECError("Measurement report exists; don't re-submit or overwrite locked evaluation")
        locked=load(args.manifest)
        if digest(locked["text"])!=locked["text_sha256"]:raise KGECError("Locked input changed")
        r=Pangram(allowed=args.allow_pangram_upload,model=args.model).analyze(locked["text"])
        save(args.report,{"measurement":r,"review_queue":review_queue(r,locked),"note":"External classification only; no automated rewrite or authorship inference."})
      elif args.cmd=="ratings":save(args.summary,rating_summary(load(args.ratings)))
      elif args.cmd=="learn":save(args.memory,learn_preferences(load(args.plan),load(args.reviews),load(args.memory) if Path(args.memory).exists() else []))
      elif args.cmd=="mutations":save(args.report,mutations())
      elif args.cmd=="blind":
        pairs,key=blind_pairs(Graph.read(args.graph),load(args.plan));save(args.pairs,pairs);save(args.key,key)
      elif args.cmd=="compare":
        save(args.comparison,compare_measurements(load(args.source_report)["measurement"],load(args.candidate_report)["measurement"],load(args.source_manifest),load(args.candidate_manifest)))
      return 0
    except (KGECError,OSError,ValueError,KeyError) as e:print("KGEC halted:",e,file=sys.stderr);return 2
if __name__=="__main__":raise SystemExit(main())
