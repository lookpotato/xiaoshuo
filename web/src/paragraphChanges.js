// Show nearby changed paragraphs together. Cap the table for very long manuscripts.
export function paragraphChanges(before, after) {
  const lines = text => text.replace(/\r\n/g,"\n").split("\n");
  const a=lines(before), b=lines(after);
  if(a.length*b.length > 1500000){
    let start=0,end=0;
    while(start<Math.min(a.length,b.length) && a[start]===b[start])start++;
    while(end<Math.min(a.length,b.length)-start && a[a.length-1-end]===b[b.length-1-end])end++;
    if(start===a.length && start===b.length)return [];
    return [{line:start+1,old:a.slice(start,a.length-end),next:b.slice(start,b.length-end)}];
  }
  const table=Array.from({length:a.length+1},()=>new Uint32Array(b.length+1));
  for(let i=a.length-1;i>=0;i--)for(let j=b.length-1;j>=0;j--){
    table[i][j]=a[i]===b[j]?table[i+1][j+1]+1:Math.max(table[i+1][j],table[i][j+1]);
  }
  const result=[];
  let i=0,j=0,group;
  while(i<a.length||j<b.length){
    if(i<a.length && j<b.length && a[i]===b[j]){i++;j++;group=null;continue;}
    if(!group){group={line:i+1,old:[],next:[]};result.push(group);}
    if(i<a.length && (j===b.length || table[i+1][j]>=table[i][j+1]))group.old.push(a[i++]);
    else group.next.push(b[j++]);
  }
  return result;
}
