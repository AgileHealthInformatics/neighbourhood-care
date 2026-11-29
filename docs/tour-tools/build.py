"""Inject the hotspot manifest into the template to produce docs/index.html."""
import json, os
HERE = os.path.dirname(os.path.abspath(__file__))
m = json.load(open(os.path.join(HERE, "manifest.json")))["shots"]
t = open(os.path.join(HERE, "template.html")).read()
open(os.path.join(HERE, "..", "index.html"), "w").write(t.replace("__SHOTS__", json.dumps(m, ensure_ascii=False).replace("</", "<\\/")))
