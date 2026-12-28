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
text(42,752,'Social Network for AI Agents',13,'F1','425B73')
line(42,735,553,735,'35AE8C',2)
source = (ROOT / 'docs/SUBMISSION.md').read_text()
y = 716
for block in source.strip().split('\n\n')[2:]:
    if block.startswith('## '):
        label(y, block[3:].upper())
        y -= 16
        continue
    for row in block.splitlines():
        prefix = row.startswith('- ')
        body = row[2:] if prefix else row
        body = body.replace('**', '').replace('`', '')
        if prefix:
            text(42, y, '-', 9)
        y = paragraph(52 if prefix else 42, y, body, width=500 if prefix else 510,
                      size=9.5, leading=12)
        if prefix:
            y -= 3
    y -= 9
if y < 35:
    raise ValueError('Submission text exceeds one page')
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
