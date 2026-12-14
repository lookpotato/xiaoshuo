import {test} from "node:test";
import assert from "node:assert/strict";
import {paragraphChanges} from "./src/paragraphChanges.js";

test("line endings and repeated paragraphs",()=>{
  assert.deepEqual(paragraphChanges("开头\r\n尾声","开头\n尾声"),[]);
  assert.deepEqual(paragraphChanges("甲\n乙\n甲","甲\n丙\n甲"),[{line:2,old:["乙"],next:["丙"]}]);
});
test("reconstruct the new version from changes",()=>{
  for (const [oldText,newText] of [
    ["一\n二","零\n一\n二\n三"],["一\n二\n三","二"],["","有字"],["空行",""],
    ["序\n".repeat(1400)+"旧\n结尾","序\n".repeat(1400)+"新\n结尾"]
  ]) {
    const lines=oldText.split("\n");
    for(const block of paragraphChanges(oldText,newText).reverse()){
      assert.deepEqual(lines.splice(block.line-1,block.old.length,...block.next),block.old);
    }
    assert.equal(lines.join("\n"),newText);
  }
});
