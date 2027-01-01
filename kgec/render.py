"""Transactional text/PDF rendering and output checks. Never overwrite source."""
from __future__ import annotations
from pathlib import Path
import os, tempfile
from .util import KGECError, compact, digest, atomic_write
from .guards import plaintext

def text_output(source,output,spans,patches):
    t=source.decode("utf-8")
    for s in reversed(spans):
        if s["id"] in patches:
            a,b=s["start"],s["end"]
            if t[a:b]!=s["text"]:raise KGECError("Text offset mismatch")
            t=t[:a]+patches[s["id"]]["text"]+t[b:]
    atomic_write(output,t)
    return {"format":"text","sha256":digest(Path(output).read_bytes()),"retained_spans":len(spans)-len(patches),"edited_spans":len(patches)}

def pdf_output(source,output,spans,patches,font_dir=None,scale=1.5):
    import fitz, numpy as np
    font_dir=Path(font_dir or "/usr/share/fonts/opentype/urw-base35")
    fonts={"regular":"NimbusRoman-Regular.otf","bold":"NimbusRoman-Bold.otf","italic":"NimbusRoman-Italic.otf"}
    if not all((font_dir/x).is_file() for x in fonts.values()):
        raise KGECError("Nimbus Roman fonts required for PDF rendering; set KGEC_FONT_DIR or install fonts-urw-base35")
    archive=fitz.Archive(str(font_dir))
    out=Path(output);out.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(suffix=".pdf",dir=out.parent);os.close(fd)
    fit={}
    try:
      with fitz.open(stream=source,filetype="pdf") as original,fitz.open(stream=source,filetype="pdf") as doc:
        for page in doc:
            bs=page.get_text("blocks")
            pg=page.number+1; edits=[]
            for s in spans:
                if s["page"]!=pg or s["id"] not in patches:continue
                b=s["block"]; old=fitz.Rect(s["bbox"])
                # Use source geometry. For the single-column serif profile infer text-column bounds from surrounding prose.
                # Other documents use exact block width rather than guessing a page-wide column.
                if 130<old.x0<150 and 450<old.x1<470 and abs(page.rect.width-612)<1:
                    left,right=134.8,466.4
                    fontsize=9.96;leading=11.95
                else:
                    left,right=old.x0,old.x1
                    d=page.get_text("dict")
                    font_sizes=[sp["size"] for line in d["blocks"][b].get("lines",[]) for sp in line.get("spans",[])] if b<len(d["blocks"]) else []
                    fontsize=float(np.median(font_sizes)) if font_sizes else 10
                    leading=fontsize*1.2
                r=fitz.Rect(left,old.y0-.25,right,old.y1+4)
                for j,o in enumerate(bs):
                    if j!=b and o[1]>=old.y1-.1 and o[1]>old.y0:r.y1=min(r.y1,o[1]-.5)
                if r.is_empty:raise KGECError("Invalid patch geometry")
                for q in edits:
                    if (r & q[2]).get_area()>0:raise KGECError("Overlapping patch regions")
                page.add_redact_annot(old,fill=False,cross_out=False)
                edits.append((s,old,r,fontsize,leading))
            if not edits:continue
            page.apply_redactions(images=0,graphics=0,text=0)
            for s,old,r,sz,lh in edits:
                css=f"""@font-face {{font-family: NR; src: url({fonts['regular']});}}
                @font-face {{font-family: NR; src: url({fonts['bold']}); font-weight:bold;}}
                @font-face {{font-family: NR; src: url({fonts['italic']}); font-style:italic;}}
                * {{font-family: NR;font-size:{sz}pt;line-height:{lh}pt;margin:0;padding:0;}}
                div,body{{text-align:justify;}} p{{margin:0;padding:0;text-indent:0;}} p+p{{text-indent:10pt;}}"""
                p=patches[s["id"]]
                if plaintext(p["html"])!=p["text"]:raise KGECError("Patch HTML/text mismatch")
                spare,shrink=page.insert_htmlbox(r,"<div>"+p["html"]+"</div>",css=css,archive=archive,scale_low=.96)
                if spare<0:raise KGECError("Layout overflow: "+s["id"])
                fit[s["id"]]={"bounds":list(r),"old":list(old),"scale":shrink}
        doc.save(tmp,garbage=4,deflate=True)
        with fitz.open(tmp) as revised:
            if len(revised)!=len(original):raise KGECError("Page count changed")
            retained=0;edited=0;outside=0
            for i,(a,b) in enumerate(zip(original,revised)):
                for s in spans:
                    if s["page"]!=i+1:continue
                    if s["id"] in patches:
                        r=fitz.Rect(fit[s["id"]]["bounds"])
                        if compact(b.get_textbox(r))!=compact(patches[s["id"]]["text"]):
                            raise KGECError("Rendered candidate mismatch "+s["id"])
                        edited+=1
                    else:
                        r=fitz.Rect(s["bbox"]);r.x0-=.2;r.y0-=.2;r.x1+=.2;r.y1+=.2
                        if compact(a.get_textbox(r))!=compact(b.get_textbox(r)):raise KGECError("Retained text changed "+s["id"])
                        retained+=1
                if len(a.get_drawings())!=len(b.get_drawings()):raise KGECError("Drawing count changed")
                pa=a.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
                pb=b.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
                if (pa.width,pa.height,pa.n)!=(pb.width,pb.height,pb.n):raise KGECError("Raster geometry changed")
                aa=np.frombuffer(pa.samples,dtype=np.uint8).reshape(pa.height,pa.width,pa.n)
                bb=np.frombuffer(pb.samples,dtype=np.uint8).reshape(pb.height,pb.width,pb.n)
                diff=np.any(aa!=bb,axis=2)
                for s in spans:
                    if s["page"]!=i+1 or s["id"] not in fit:continue
                    rr=fitz.Rect(fit[s["id"]]["bounds"])|fitz.Rect(fit[s["id"]]["old"])
                    x0=max(0,int(rr.x0*scale)-3);y0=max(0,int(rr.y0*scale)-3)
                    x1=min(pa.width,int(rr.x1*scale)+4);y1=min(pa.height,int(rr.y1*scale)+4)
                    diff[y0:y1,x0:x1]=False
                outside+=int(diff.sum())
            if outside:raise KGECError(f"Raster outside patch changed ({outside} pixels)")
            result={"format":"pdf","pages":len(revised),"retained_spans":retained,"edited_spans":edited,"raster_outside_diff_pixels":outside,"render_scale":scale,"sha256":digest(Path(tmp).read_bytes()),"fit":fit}
      os.link(tmp,out)
      return result
    finally:
      if os.path.exists(tmp):os.unlink(tmp)
