import unittest,tempfile,copy,json
from pathlib import Path
from kgec.util import KGECError,digest,fingerprint
from kgec.graph import Graph,ingest,verify_source,review_annotations
from kgec.guards import test as guard
from kgec.providers import Replay,CompatibleChat
from kgec.compiler import plan,approvals_for,compile_document,validate_plan
from kgec.voice import build_profile,measure,rating_summary
from kgec.pangram import Pangram,lock_text,review_queue,validate

SOURCE="On the held-out tasks, method A used 10% fewer tokens than B under dry conditions [7]; comparable success was not established.\n\nTheorem 1. No changes are permitted here.\n"
ACK=["source_only","reordered_terms"]
GOOD="<p>Under dry conditions on the held-out tasks, method A used 10% fewer tokens than B [7]; comparable success was not established.</p>"
CLAIM={"assertion":"10% fewer tokens under dry conditions; noninferiority unknown","must_contain":["10% fewer tokens","than B","dry conditions","not established"],"must_not_contain":["outperforms"]}
ANNOT={"b:01:00":{"role":"results","claims":[CLAIM],"links":[{"type":"QUALIFIED_BY","to":"b:01:01"}]}}
class Fixture(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.d=Path(self.tmp.name);self.source=self.d/"source.txt";self.source.write_text(SOURCE)
    self.g=ingest(self.source,review_annotations(self.source,ANNOT,"fixture"))
    self.provider=Replay({"candidates":{"b:01:00":{"html":GOOD}}})
    self.plan=plan(self.g,self.source,self.provider)
 def tearDown(self):self.tmp.cleanup()
 def test_ingest_and_source(self):
    self.assertEqual(len(self.g.spans),2);self.assertEqual(len(self.g.eligible),1)
    verify_source(self.g,self.source)
 def test_default_keep(self):self.assertEqual(len(ingest(self.source).eligible),0)
 def test_formal_protection(self):
    with self.assertRaises(KGECError):review_annotations(self.source,{"b:01:01":{"role":"proof","claims":["x"]}},"fixture")
 def test_context_has_required_evidence(self):
    ctx=self.g.context("b:01:00");self.assertIn("b:01:01",{n["id"] for n in ctx["nodes"]})
 def test_context_budget_fail_closed(self):
    with self.assertRaises(KGECError):self.g.context("b:01:00",10)
    self.assertFalse(plan(self.g,self.source,self.provider,max_chars=10)["patches"])
 def test_good_patch(self):self.assertEqual(len(self.plan["patches"]),1)
 def test_wrong_number(self):
    self.assertFalse(all(guard(SOURCE.split("\n\n")[0],GOOD.replace("10%","11%"),[{"id":"c",**CLAIM}])[0].values()))
 def test_review_required(self):
    with self.assertRaises(KGECError):compile_document(self.g,self.source,self.plan,self.d/"out.txt")
 def test_duplicate_reviewer_not_sufficient(self):
    a=approvals_for(self.plan,"same","author",["b:01:00"])+approvals_for(self.plan,"same","technical",["b:01:00"])
    with self.assertRaises(KGECError):compile_document(self.g,self.source,self.plan,self.d/"out.txt",a)
 def test_final_approved(self):
    from kgec.technical import decide
    a=decide(self.g,self.source,self.plan,approvals_for(self.plan,"Alice","author",["b:01:00"]),span="b:01:00",claim="claim:b:01:00:0",reviewer="Bob",decision="approve",quote="10% fewer tokens",reason="Verified the source and qualification.",acknowledge=ACK)
    r=compile_document(self.g,self.source,self.plan,self.d/"out.txt",a)
    self.assertEqual(r["status"],"REVIEW_APPROVED");self.assertIn("Theorem 1.",(self.d/"out.txt").read_text())
    self.assertEqual(self.source.read_text(),SOURCE)
 def test_rejection_blocks_commit(self):
    a=approvals_for(self.plan,"Alice","author",["b:01:00"])+approvals_for(self.plan,"Bob","technical",["b:01:00"],"reject")
    with self.assertRaises(KGECError):compile_document(self.g,self.source,self.plan,self.d/"out.txt",a)
 def test_preview_explicit(self):
    r=compile_document(self.g,self.source,self.plan,self.d/"preview.txt",preview=True);self.assertEqual(r["status"],"UNAPPROVED_PREVIEW")
    with self.assertRaises(KGECError):compile_document(self.g,self.source,self.plan,self.d/"unlabelled.txt",preview=True)
 def test_source_stale(self):
    self.source.write_text(SOURCE+"changed")
    with self.assertRaises(KGECError):validate_plan(self.g,self.source,self.plan)
 def test_patch_tamper(self):
    self.plan["patches"][0]["text"]="tamper"
    with self.assertRaises(KGECError):validate_plan(self.g,self.source,self.plan)
 def test_dependency_changed(self):
    raw=copy.deepcopy(self.g.raw);next(n for n in raw["nodes"] if n["type"]=="claim_obligation")["assertion"]+=" revised"
    with self.assertRaises(KGECError):validate_plan(Graph(raw),self.source,self.plan)
 def test_unrelated_node_does_not_invalidate(self):
    raw=copy.deepcopy(self.g.raw);raw["nodes"].append({"id":"unrelated","type":"concept","title":"unrelated"})
    self.assertTrue(validate_plan(Graph(raw),self.source,self.plan))
 def test_graph_integrity(self):
    raw=copy.deepcopy(self.g.raw);raw["edges"].append({"from":"ghost","to":"doc:original","type":"x"})
    with self.assertRaises(KGECError):Graph(raw)
 def test_screen_uncertain_keeps(self):
    class Reviewer:
      def semantic_screen(self,*a):return {"decision":"uncertain","issues":["ambiguous"]}
    self.assertFalse(plan(self.g,self.source,self.provider,reviewer=Reviewer())["patches"])
 def test_no_source_overwrite(self):
    with self.assertRaises(KGECError):compile_document(self.g,self.source,self.plan,self.source,preview=True)
 def test_protected_policy_commit(self):
    raw=copy.deepcopy(self.g.raw);next(n for n in raw["nodes"] if n["id"]=="b:01:00")["protected"]=True
    with self.assertRaises(KGECError):validate_plan(Graph(raw),self.source,self.plan)
class Guards(unittest.TestCase):
 def setUp(self):
    self.base="Method A used 10% fewer tokens under dry conditions [7]; success was not established. The signed difference was −4.2."
    self.claim=[{"id":"c","must_contain":["10% fewer tokens","dry conditions","not established"],"must_not_contain":["superior"]}]
 def passes(self,t):return all(guard(self.base,"<p>"+t+"</p>",self.claim)[0].values())
 def test_identity(self):self.assertTrue(self.passes(self.base))
 def test_mutations(self):
    for a,b in [("10%","9%"),("−4.2","4.2"),("tokens","calls"),("dry","wet"),("not established","established"),("[7]","[8]"),("fewer","more"),("10%","10"),("Method A","Method A superior"),("−4.2","−4.3")]:
       with self.subTest(a=a,b=b):self.assertFalse(self.passes(self.base.replace(a,b)))
 def test_markup(self):
    for s in ["<img src='x'>","<p onload='x'>a</p>","<p>x","<!--x-->a"]:
      with self.subTest(s=s),self.assertRaises(KGECError):guard(self.base,s,self.claim)
class Voice(unittest.TestCase):
 def corpus(self):
    return [{"document_id":str(i),"split":"train","provenance":"author_verified","consent":True,"role":"results","text":f"Sample {i}. We measured the effect."} for i in range(3)]+[{"document_id":"held","split":"heldout","provenance":"author_verified","consent":True,"role":"results","text":"We measured a different effect."}]
 def test_voice_measure(self):
    p=build_profile(self.corpus());self.assertEqual(p["profiles"]["results"]["status"],"documented")
    self.assertIsNotNone(p["heldout"][0]["distance"])
    self.assertEqual(measure("We measured.","We measured.","results",p)["source_distance"],measure("We measured.","We measured.","results",p)["candidate_distance"])
 def test_leakage(self):
    c=self.corpus();c[-1]["document_id"]="0"
    with self.assertRaises(KGECError):build_profile(c)
 def test_no_consent(self):
    c=self.corpus();c[0]["consent"]=False
    with self.assertRaises(KGECError):build_profile(c)
 def test_provisional(self):self.assertEqual(build_profile(self.corpus()[:1])["profiles"]["results"]["status"],"provisional")
 def test_ratings_missing(self):self.assertIsNone(rating_summary([])["mean_voice_rating"])
 def test_rating_summary(self):self.assertEqual(rating_summary([{"voice":4,"fidelity":5},{"voice":2,"fidelity":5}])["mean_voice_rating"],3)
class External(unittest.TestCase):
 def test_model_requires_consent(self):
    with self.assertRaises(KGECError):CompatibleChat(url="https://example.com",model="x",api_key="x")
 def test_pangram_requires_consent(self):
    with self.assertRaises(KGECError):Pangram("test")
 def test_mock_pangram_roundtrip(self):
    locked=lock_text([("a","Alpha"),("b","Beta")]);text=locked["text"];calls=[]
    def fake(url,method,headers,payload=None):
      calls.append((url,method,payload));self.assertEqual(headers["x-api-key"],"test")
      if url.endswith("/models"):return {"models":["default"]}
      if method=="POST":self.assertFalse(payload["public_dashboard_link"]);return {"task_id":"fixture"}
      return {"stage":"STAGE_SUCCESS","text":text,"version":"fixture","fraction_ai":.5,"fraction_ai_assisted":0,"fraction_human":.5,"windows":[{"start_index":0,"end_index":5,"text":"Alpha","label":"AI Generated","confidence":"High"},{"start_index":7,"end_index":11,"text":"Beta","label":"Human Written","confidence":"High"}]}
    r=Pangram("test",allowed=True,request=fake).analyze(text);self.assertEqual(len(calls),3)
    self.assertEqual(review_queue(r,locked)[0]["spans"],["a"])
    self.assertIn("no automatic rewrite",review_queue(r,locked)[0]["action"])
 def test_mismatched_result(self):
    with self.assertRaises(KGECError):validate({"stage":"STAGE_SUCCESS","text":"different"},"source","x","default")
 def test_bad_fractions(self):
    with self.assertRaises(KGECError):validate({"stage":"STAGE_SUCCESS","text":"s","fraction_ai":2,"fraction_ai_assisted":0,"fraction_human":0},"s","x","default")
 def test_locked_mismatch(self):
    with self.assertRaises(KGECError):review_queue({"text_sha256":"x","windows":[]},lock_text([("a","source")]))
 def test_bad_offsets_ignored(self):
    t="hello";r=validate({"stage":"STAGE_SUCCESS","text":t,"fraction_ai":1,"fraction_ai_assisted":0,"fraction_human":0,"windows":[{"start_index":0,"end_index":999,"text":t}]} ,t,"mock","default")
    self.assertFalse(review_queue(r,lock_text([("a",t)])))

class Evaluation(unittest.TestCase):
 def test_mutation_benchmark(self):
    from kgec.evaluate import mutations
    r=mutations();self.assertEqual(r["total"],13);self.assertEqual(r["mutation_rejection_recall"],1)
 def test_preferences_only_explicit_author(self):
    from kgec.voice import learn_preferences,attach_preferences
    plan_doc={"patches":[{"patch_hash":"abc","span":"b","voice_measure":{"role":"results"}}]}
    a={"patch_hash":"abc","span":"b","role":"author","reviewer":"Alice","decision":"approve","preference":"Prefer explicit conditions","timestamp":"test"}
    m=learn_preferences(plan_doc,[a]);self.assertEqual(len(m),1);self.assertEqual(attach_preferences({},m)["profiles"]["results"]["approved_preferences"],["Prefer explicit conditions"])
    self.assertFalse(learn_preferences(plan_doc,[{**a,"role":"technical"}]))
 def test_compare_locked(self):
    from kgec.evaluate import compare_measurements
    a=lock_text([("a","A")]);b=lock_text([("a","B")]);a.update({"variant":"source","source_sha256":"x"});b.update({"variant":"candidate","source_sha256":"x"})
    ra={"model":"mock","version":"test","text_sha256":a["text_sha256"],"fraction_ai":.5}
    rb={**ra,"text_sha256":b["text_sha256"],"fraction_ai":.4}
    self.assertAlmostEqual(compare_measurements(ra,rb,a,b)["difference_percentage_points"],-10)
    with self.assertRaises(KGECError):compare_measurements(ra,{**rb,"version":"new"},a,b)

class AnnotationTests(unittest.TestCase):
 def test_annotator_quotes_and_anchor_bound(self):
    from kgec.providers import suggest_annotations
    with tempfile.TemporaryDirectory() as td:
      src=Path(td)/"s.txt";src.write_text("We measured 10 tokens.\n\nResults were preliminary.")
      g=ingest(src)
      class FakeModel:
        def call(self,*a):return {"role":"result","claims":[{"assertion":"10 tokens","quote":"10 tokens"}],"links":[{"type":"QUALIFIED_BY","to":"b:01:01"}]}
      r=suggest_annotations(FakeModel(),g,["b:01:00"]);self.assertEqual(r["status"],"UNREVIEWED_ANNOTATION_SUGGESTIONS")
      with self.assertRaises(KGECError):ingest(src,r["annotations"])
      self.assertEqual(len(ingest(src,review_annotations(src,r,"fixture")).eligible),1)
      class BadModel:
        def call(self,*a):return {"role":"result","claims":[{"assertion":"invented","quote":"20 tokens"}]}
      with self.assertRaises(KGECError):suggest_annotations(BadModel(),g,["b:01:00"])

if __name__=="__main__":unittest.main()
