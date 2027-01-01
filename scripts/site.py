"""Build public reference pages from the checked-in guides."""
import html
import hashlib
from pathlib import Path
import shutil
import markdown

root = Path(__file__).resolve().parents[1]
dest = root/"build/site"
dest.mkdir(parents=True,exist_ok=True)
pages = {"index":("Quick start","docs/developers.md"),"reference":("Language reference","MIRAPGL.md"),
         "cookbook":("Cookbook","COOKBOOK.md"),"ai":("AI assistants","AI_COOKBOOK.md"),
         "architecture":("Architecture","docs/ARCHITECTURE.md"),"ledger":("Specification","docs/instructions.md")}
links = " ".join(f'<a href="{key}.html">{name}</a>' for key,(name,_) in pages.items())
for key,(title,source) in pages.items():
    md = markdown.Markdown(extensions=["toc","tables","fenced_code","sane_lists"])
    raw = (root/source).read_text("utf8")
    article = md.convert(raw).replace('<code class="language-mermaid">','<code class="mermaid">')
    mermaid = '<script type="module">import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";mermaid.initialize({startOnLoad:true,securityLevel:"strict"})</script>' if 'class="mermaid"' in article else ''
    page = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>MiraPGL · """+html.escape(title)+"""</title>
<style>
body{margin:0;color:#172439;background:#fcfdff;font:17px/1.65 system-ui}
header{padding:1em 4vw;background:#102139;color:white}header a{color:#afecdf;margin-right:1.3em;font-size:.9rem}
main{max-width:1250px;margin:auto;display:grid;grid-template-columns:260px minmax(0,1fr);gap:4vw;padding:3vw}
aside{position:sticky;top:1em;max-height:93vh;overflow:auto;font-size:14px}a{color:#006963;text-underline-offset:3px}
input{padding:.7em;width:94%}ul{padding-left:1.2em}h1,h2,h3{line-height:1.2;letter-spacing:-.03em}
pre{padding:1em;border-radius:7px;color:#cff8eb;background:#102139;overflow:auto}code{font-size:.92em}
table{display:block;overflow:auto;border-collapse:collapse;font-size:.9em}td,th{border:1px solid #cad6dd;text-align:left;padding:.6em;vertical-align:top}
tr:nth-child(even){background:#edf5f8}article{overflow-wrap:anywhere}svg{background:white}
@media(max-width:760px){main{display:block}aside{position:static;max-height:32vh}header a{display:inline-block}}
</style><header><strong>MiraPGL / 1.1</strong><nav>"""+links+""" <a href="https://github.com/garuda9/MiraPGL">GitHub</a></nav></header>
<main><aside><details open><summary>On this page</summary><input type="search" placeholder="Filter headings" aria-label="Filter headings">"""+md.toc+"""</details></aside><article>"""+article+"""</article></main>
<script>document.querySelector('input').oninput=e=>document.querySelectorAll('aside li').forEach(li=>li.hidden=!li.textContent.toLowerCase().includes(e.target.value.toLowerCase()))</script>"""+mermaid+"</html>"
    (dest/(key+".html")).write_text(page,"utf8")
for file in ("llms.txt","llms-full.txt","mirapgl/knowledge/examples.jsonl","LICENSE",
             "MIRAPGL.md","AI_COOKBOOK.md","COOKBOOK.md","docs/ARCHITECTURE.md",
             "docs/gpt-instructions.txt"):
    shutil.copy(root/file,dest)
artifacts = ["MiraPGL-Setup.exe","MiraPGL-Windows.zip","org.mirapgl_1.2.0.jar",
             "MiraPGL-IntelliJ.jar","mirapgl.vsix","mirapgl-1.2.0-py3-none-any.whl"]
if all((dest.parent/name).is_file() for name in artifacts):
    hashes = []
    for name in artifacts:
        shutil.copyfile(dest.parent/name,dest/name)
        hashes.append(hashlib.sha256((dest/name).read_bytes()).hexdigest()+"  "+name)
    (dest/"SHA256SUMS.txt").write_text("\n".join(hashes)+"\n","ascii")
print("Built",len(pages),"pages")
