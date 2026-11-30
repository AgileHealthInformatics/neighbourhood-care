"""Inject the hotspot manifest and the recorded scenario evidence into the template to produce docs/index.html."""
import json, os
HERE = os.path.dirname(os.path.abspath(__file__))
m = json.load(open(os.path.join(HERE, "manifest.json")))["shots"]
ev = json.load(open(os.path.join(HERE, "..", "evidence", "scenario-results.json")))
js = lambda x: json.dumps(x, ensure_ascii=False).replace("</", "<\\/")
t = open(os.path.join(HERE, "template.html")).read()
out = t.replace("__SHOTS__", js(m)).replace("__EVIDENCE__", js(ev)).replace("__NSHOTS__", str(len(m)))
open(os.path.join(HERE, "..", "index.html"), "w").write(out)
