import assert from "node:assert/strict";
import { inspect, figures } from "./inspect.js";
assert.equal(inspect("1/3 (33.3%) p < .05").flags.length,0);
assert.equal(inspect("5 折交叉验证 10-fold cross-validation 30/50 (70%) p = 1.2").flags.length,3);
assert.deepEqual((await figures(["ComfyUI","123","123"].map(s=>new File([s],s)))).map(x=>x[2]),["tag","same"]);