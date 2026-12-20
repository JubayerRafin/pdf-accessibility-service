const fs=require('fs'); const L=require('pdf-lib'); const S=require(require('path').join(__dirname, '../src/samples.js'));
const out=require('path').join(__dirname, '../samples/out/gen'); fs.mkdirSync(out,{recursive:true});
(async()=>{
 fs.writeFileSync(out+'/sample-good.pdf', await S.good(L));
 fs.writeFileSync(out+'/sample-bad.pdf', await S.bad(L));
 // long form with link + field, untagged, no outline
 const d=await L.PDFDocument.create(); const f=await d.embedFont(L.StandardFonts.Helvetica);
 for(let i=0;i<25;i++){const p=d.addPage(); p.drawText('Page '+(i+1)+' of a long policy document with plenty of words.',{x:50,y:700,size:12,font:f});}
 const form=d.getForm(); const tf=form.createTextField('dob'); tf.addToPage(d.getPage(0),{x:50,y:600,width:200,height:20});
 const tf2=form.createTextField('name'); tf2.addToPage(d.getPage(0),{x:50,y:560,width:200,height:20}); tf2.acroField.dict.set(L.PDFName.of('TU'),L.PDFHexString.fromText('Your full name'));
 d.setTitle('Leave_policy_v3_final.docx');
 fs.writeFileSync(out+'/long-form.pdf', await d.save());
 fs.writeFileSync(out+'/not-a-pdf.pdf', 'hello, I am just text');
})();
