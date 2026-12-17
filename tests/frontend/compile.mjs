import fs from 'node:fs';import path from 'node:path';
import {transformWithOxc} from '../../frontend/node_modules/vite/dist/node/index.js';
const root=path.resolve(process.argv[2]);
const out=process.argv[3]?path.resolve(process.argv[3]):path.join(root,'.qa-build');
if(path.dirname(out)!==root||!/^\.qa-build(?:-[\w-]+)?$/.test(path.basename(out)))throw Error('Unexpected test build path');
fs.mkdirSync(out,{recursive:true});
function walk(dir){return fs.readdirSync(dir,{withFileTypes:true}).flatMap(e=>e.isDirectory()?walk(path.join(dir,e.name)):[path.join(dir,e.name)])}
for(const file of walk(path.join(root,'src')).filter(f=>/\.[jt]sx?$/.test(f))){
 let source=fs.readFileSync(file,'utf8').replace(/^import\s+['"][^'"]+\.css['"];?\s*$/gm,'');
 const result=await transformWithOxc(source,file,{jsx:{runtime:'automatic'}});
 const code=result.code.replace(/(from\s*|import\s*)['"](\.\.?\/[^'"]+)['"]/g,(all,lead,rel)=>`${lead}'${/\.jsx?$/.test(rel)?rel.replace(/\.jsx$/,'.js'):rel+'.js'}'`);
 const dest=path.join(out,path.relative(path.join(root,'src'),file).replace(/\.jsx$/,'.js'));fs.mkdirSync(path.dirname(dest),{recursive:true});fs.writeFileSync(dest,code);
}
