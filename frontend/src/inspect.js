export function inspect(text){
  const flags=[], folds=new Set();
  let count=0;
  text.normalize("NFKC").split("\n").forEach((s,i)=>{
    function flag(m,key,value=""){flags.push([i+1,m[0],key,value]);}
    for(const m of s.matchAll(/\bp\s*([<>=])\s*(-?\d*\.?\d+(?:e[+-]?\d+)?)(%?)/gi)){
      count++;
      const n=Number(m[2])/(m[3]?100:1);
      if(n<0||n>1||(n===0&&m[1]==="<")||(n===1&&m[1]===">")) flag(m,"p");
    }
    for(const m of s.matchAll(/(\d+)\s*\/\s*(\d+)\s*[(=,]\s*(\d+(?:\.\d+)?)%/g)){
      count++;
      const expected=100*m[1]/m[2],digits=(m[3].split(".")[1]||"").length;
      if(!+m[2])flag(m,"zero");
      else if(Math.abs(expected-m[3])>0.5*10**(-digits)+1e-10)flag(m,"ratio",+expected.toFixed(4)+"%");
    }
    for(const m of s.matchAll(/(\d+)\s*-?\s*(?:折交叉验证|fold cross[- ]validation)/gi)){
      count++;
      if(folds.size&&!folds.has(m[1]))flag(m,"fold",[...folds][0]);
      folds.add(m[1]);
    }
  });
  return {flags,count};
}

export async function figures(files){
  const flags=[],seen=[];
  for(const f of files){
    const bytes=new Uint8Array(await f.arrayBuffer());
    const tag=new TextDecoder("latin1").decode(bytes).match(/trainedAlgorithmicMedia|Stable Diffusion|Midjourney|ComfyUI/i);
    if(tag)flags.push([0,f.name,"tag",tag[0]]);
    const same=seen.find(([name,b])=>b.length===bytes.length&&b.every((v,i)=>v===bytes[i]));
    if(same)flags.push([0,f.name,"same",same[0]]);
    else seen.push([f.name,bytes]);
  }
  return flags;
}