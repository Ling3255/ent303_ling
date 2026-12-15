import {useState} from "react";
import {useI18n} from "../i18n.jsx";
import {inspect,figures} from "../inspect.js";

export default function Correctness(){
  const {lang}=useI18n();
  const l=(z,e)=>lang==="zh"?z:e;
  const [text,setText]=useState(""),[files,setFiles]=useState([]),[report,set]=useState(null),[busy,wait]=useState(false);
  const invalid=files.length>8||files.some(f=>f.size>10485760||!["image/jpeg","image/png","image/webp"].includes(f.type));
  const labels={
    p:l("请核对 p 值范围和不等号","Check p-value bounds and inequality"),
    zero:l("分母为零","Zero denominator"),
    ratio:l("按分数计算约为","Expected percentage"),
    fold:l("若为同一实验，请核对前文折数","If the experiment is the same, compare with earlier fold count"),
    tag:l("可能的生成工具标记","Possible generation marker"),
    same:l("与此文件完全相同","Identical file")
  };
  async function run(){
    wait(true);
    try{
      const r=inspect(text);
      r.flags.push(...await figures(files));
      set(r);
    }catch{set({error:true});}
    finally{wait(false);}
  }
  return <section className="audit">
    <div className="hero"><h1>{l("核对稿件中的数字与实验图片","Check your numbers and figures")}</h1>
    <p>{l("无需参考文献。此页在浏览器内处理，稿件和图片不会上传或保存到历史记录。","No references needed. This page processes files in your browser without uploads or saved history.")}</p></div>
    <div className="audit-grid">
    <div>
      <button className="link" style={{float:"right"}} disabled={busy||!!text} onClick={()=>{set(null);setText(l("摘要：30/50 (70%) 完成随访。\n方法：5 折交叉验证。\n结果：10 折交叉验证，p = 1.2。","Abstract: 30/50 (70%) completed follow-up.\nMethods: 5-fold cross-validation.\nResults: 10-fold cross-validation, p = 1.2."));}}>{l("填入示例","Try example")}</button>
      <label htmlFor="draft">{l("论文正文","Manuscript")}</label>
      <textarea id="draft" rows={8} disabled={busy} maxLength={50000} value={text} placeholder={l("粘贴摘要、方法或结果…","Paste your abstract, methods or results…")} onChange={e=>{setText(e.target.value);set(null);}}/>
      <small>{text.length} / 50,000</small>
      <label htmlFor="fig">{l("实验图片","Figures")} · PNG / JPG / WebP</label>
      <input id="fig" type="file" multiple accept="image/jpeg,image/png,image/webp" disabled={busy} onChange={e=>{setFiles([...e.target.files]);set(null);}}/>
      <small role={invalid?"alert":undefined}>{l("最多 8 张，每张 ≤ 10 MB","Up to 8 images, 10 MB each")}</small>
      <button className="primary" disabled={busy||invalid||(!text.trim()&&!files.length)} onClick={run}>{busy?"…":l("开始正确性检测","Check draft")}</button>
    </div>
    <aside aria-live="polite">
    {report?.error&&<p role="alert">{l("图片读取失败，请重新选择","Unable to read files. Select again.")}</p>}
    {report?.flags?<><h2>{l("待复核","Review")} · {report.flags.length}</h2>
      <p>{l("识别的文本模式","Text patterns found")} · {report.count}　{l("图片","Figures")} · {files.length}</p>
      {!report.flags.length&&<p>{l("未触发上述检测规则，其他内容仍需人工复核。","No flags under these rules. Review uncovered content manually.")}</p>}
      {report.flags.map(([line,q,key,value],i)=><article key={i}><strong>{line?l("第 "+line+" 行","Line "+line)+" · ":""}{q}</strong><div>{labels[key]} {value}</div></article>)}</>:<>
      <h2>{l("检测范围","What we check")}</h2>
      <ul><li>{l("分数与百分比是否相符，例如 30/50 (70%)","Fraction and percentage agreement, e.g. 30/50 (70%)")}</li>
      <li>{l("p 值范围与交叉验证折数变化","p-value bounds and cross-validation fold changes")}</li>
      <li>{l("完全重复的图片文件及生成工具标记","Identical image files and generation markers")}</li></ul></>}
      <div className="audit-note">{l("文件标记可能缺失或误触发，无法判定图片是否由 AI 生成。此版本不核实外部事实，也不重算统计检验。","Markers can be missing or misleading. They cannot establish AI authorship. External facts and statistical tests are not verified.")}</div>
    </aside></div>
  </section>;
}