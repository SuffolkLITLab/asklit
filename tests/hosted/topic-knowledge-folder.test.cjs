const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const source=fs.readFileSync("asklit/hosted/static/studio.js","utf8");
const plan=vm.runInNewContext("(" + source.slice(source.indexOf("function planKnowledgeFolder"),source.indexOf("function selectedKnowledgeFolder")) + ")");
const file=(folder,name,size=25)=>({name,size,webkitRelativePath:"readings/"+folder+"/"+name});
test("folder upload routes matching reading documents to their own knowledge base",()=>{
  const actual=plan([file("week-one","guide.pdf"),file("week-two","guide.pdf"),file("week-two","prompt.txt"),file("week-two","metadata.yaml"),file("other","guide.pdf")],new Set(["week-one","week-two"]));
  assert.deepEqual(Array.from(actual,x=>x.knowledgebase+"/"+x.file.name),["week-one/guide.pdf","week-two/guide.pdf"]);
});
test("folder upload refuses duplicate and oversized source files",()=>{
  assert.throws(()=>plan([file("week-one","guide.pdf"),file("week-one","guide.pdf")],new Set(["week-one"])),/Duplicate document/);
  assert.throws(()=>plan([file("week-one","guide.pdf",11*1024*1024)],new Set(["week-one"])),/Invalid file size/);
});
