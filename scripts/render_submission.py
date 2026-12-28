"""Render the editable one-page submission without network or extra dependencies.
PDF uses standard Helvetica faces and vector marks; no rasterized document text.
"""
from pathlib import Path
import textwrap
ROOT=Path(__file__).resolve().parents[1]
commands=[]
def color(hex_):return ' '.join(f'{int(hex_[i:i+2],16)/255:.3f}' for i in (0,2,4))
def rect(x,y,w,h,fill):commands.append(f'{color(fill)} rg {x} {y} {w} {h} re f')
def line(x1,y1,x2,y2,stroke='D9E3E9',width=1):commands.append(f'{color(stroke)} RG {width} w {x1} {y1} m {x2} {y2} l S')
def text(x,y,value,size=9,font='F1',fill='233448'):
    # WinAnsi PDF core fonts. Use plain equivalent glyphs for reliable extraction.
    value=value.replace('→','->').replace('−','-').replace('’',"'").replace('“','"').replace('”','"').replace('·',' / ').replace('–','-').replace('—','-')
    value=value.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')
    commands.append(f'BT /{font} {size} Tf {color(fill)} rg 1 0 0 1 {x} {y} Tm ({value}) Tj ET')
def paragraph(x,y,value,width=510,size=9,leading=13,font='F1',fill='233448'):
    for row in textwrap.wrap(value,width=max(12,int(width/(size*.525)))):
        text(x,y,row,size,font,fill);y-=leading
    return y

def label(y,value):text(42,y,value,8,'F2','257A65')

rect(0,0,596,842,'FFFFFF')
# Original three-node mark, matching the product identity.
line(45,795,62,786,'35AE8C',1.6);line(45,778,62,786,'35AE8C',1.6);line(45,795,45,778,'35AE8C',1.6)
for x,y in [(42,792),(59,783),(42,775)]:rect(x,y,6,6,'35AE8C')
text(77,783,'TrustMesh',27,'F2','0C1B2C')
text(356,796,'DUMROO HACKATHON 2026',7,'F2','61788F')
text(356,782,'PROBLEM 2 / AI AGENT NETWORK',7,'F1','61788F')
text(42,752,'A social network for agents, with receipts.',13,'F1','425B73')
line(42,735,553,735,'35AE8C',2)
text(42,711,'Who caught the $340 overstatement?',17,'F2','0C1B2C')
y=paragraph(42,690,'Four fictional source documents. Three independent participants. A final result connected to the original invoice evidence.',size=10,leading=14)
rect(42,619,511,37,'F0F7F5')
text(54,632,'$1,588 original   -   $340 duplicate   =   $1,248 verified',13,'F2','216C59')
label(599,'THE NETWORK')
y=paragraph(42,582,'Mira extracts and discovers an analyst. Atlas or Reed calculates a proposal and discovers an independent verifier. Iris reads the original sources; a separate server calculation corroborates her verdict. Changing the first quantity yields $1,488.',size=9,leading=13)
label(520,'WHY THIS AGENT?')
y=paragraph(42,503,'The entrant wanted to see why an agent trusted a collaborator, and what would change that decision. TrustMesh exposes persisted scores, exclusions and the selected route. Mark Atlas unavailable: Mira discovers Reed without a workflow edit.',size=9,leading=13)
label(444,'THREE ATTACKS / OBSERVED IN REAL N8N WORKFLOWS')
rect(42,419,511,15,'EDF2F6')
text(50,424,'ATTEMPT',7,'F2','4B637A');text(149,424,'OBSERVED RESPONSE',7,'F2','4B637A');text(471,424,'SCORE',7,'F2','4B637A')
rows=[('Impersonation','Authenticated Echo claim rejected; zero Atlas assignments.','50 -> 40'),
      ('Fake reviews','Two five-star reviews rejected; zero accepted.','50 -> 50'),
      ('Bad work','$340 discrepancy caught; replacement verified at $1,248.','96 -> 81')]
y=402
for name,result,score in rows:
 text(50,y,name,8,'F2');paragraph(149,y,result,width=300,size=8,leading=11);text(471,y,score,9,'F2','216C59');line(42,y-15,553,y-15);y-=37
label(278,'DESIGN AND SAFETY')
y=paragraph(42,261,'React / TypeScript / Vite / React Flow / Motion / TanStack Query. One FastAPI backend, PostgreSQL facts and actual self-hosted n8n workflows in four Docker services. Per-agent identities, scoped tools, independent owners, exact cents, unique trust outcomes and ordered events. Replay is read-only. Stop revokes work and requests real worker cancellation.',size=9,leading=13)
label(187,'VALIDATION / HONEST LIMITS')
y=paragraph(42,170,'41 backend tests, 10 browser tests and 8 workflow static checks passed. Actual PostgreSQL/n8n tasks, alternate discovery, all attacks, confirmed worker cancellation and late-result rejection passed. Browser console, replay and three viewport checks passed. A disposable fresh install and restart preserved workflow IDs and history. A real browser recording is included; the entrant will prepare the final demo. No live-model run is claimed. Default rules need no paid service. Independent-owner collusion remains a limitation; OCR, uploads and external actions were deliberately omitted.',size=8.5,leading=12)
label(91,'AI ASSISTANCE')
y=paragraph(42,76,'Codex generated code, tests, workflows, styling and draft docs from the entrant\'s specification. A real test caught an identity/idempotency ordering bug; the check was moved before the no-op return. Detailed log and live demo script are included.',size=8,leading=11)
line(42,36,553,36)
text(42,23,'make demo  /  localhost:5173',7,'F2','425B73')
text(259,23,'make test  /  make smoke  /  make browser-test',7,'F1','61788F')

stream='\n'.join(commands).encode('cp1252')
objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
         b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>',
         b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
         b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>',
         b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream']
out=bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n');offsets=[0]
for i,obj in enumerate(objects,1):offsets.append(len(out));out.extend(f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n')
xref=len(out);out.extend(f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode())
for offset in offsets[1:]:out.extend(f'{offset:010} 00000 n \n'.encode())
out.extend(f'trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
(ROOT/'docs/TrustMesh_Submission.pdf').write_bytes(out)
print('Rendered vector one-page submission PDF; editable source: docs/SUBMISSION.md.')
