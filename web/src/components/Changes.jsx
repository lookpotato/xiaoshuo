import {useMemo} from "react";
import {paragraphChanges} from "../paragraphChanges";

export default function Changes({before,after,children}){
  const rows=useMemo(()=>paragraphChanges(before,after),[before,after]);
  return <details className="changes">
    <summary>{rows.length?"对照两稿 · "+rows.length+" 处变化":"两稿文字相同"}</summary>
    {rows.length>0 && <div className="differences">
      {rows.map((row,i)=><section key={i}><small>原稿第 {row.line} 行附近</small>
        {row.old.length>0 && <p><b>原稿</b>{row.old.join("\n")||"（空行）"}</p>}
        {row.next.length>0 && <p className="added"><b>现稿</b>{row.next.join("\n")||"（空行）"}</p>}
      </section>)}
    </div>}
    {children}
  </details>;
}
