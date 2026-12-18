import {build} from 'esbuild';
import {transformAsync} from '@babel/core';
import linker from '@angular/compiler-cli/linker/babel';
import {readFile} from 'node:fs/promises';

await build({
  entryPoints:['out/main.js'],bundle:true,minify:true,outfile:'dist/app.js',
  // Zone.js must observe promise continuations after Angular event handlers.
  supported:{'async-await':false},
  define:{ngDevMode:'false',ngJitMode:'false'},
  plugins:[{
    name:'angular-linker',
    setup(builder){
      builder.onLoad({filter:/node_modules\/@angular\/.*\.mjs$/}, async ({path})=>{
        const code=await readFile(path,'utf8');
        if(!code.includes('ngDeclare'))return;
        const output=await transformAsync(code,{filename:path,configFile:false,babelrc:false,
          compact:true,plugins:[[linker,{linkerJitMode:false}]]});
        return {contents:output.code,loader:'js'};
      });
    }
  }]
});
