// Optional local verification using PostgreSQL compiled to WebAssembly.
const { PGlite } = require("@electric-sql/pglite");
const { readFileSync } = require("node:fs");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");

async function test() {
  const pg = new PGlite();
  const statements = JSON.parse(execFileSync(process.env.PYTHON || "python", ["-c", `
import sqlite3, json
from repair.graph import load_day, run
from repair.storage import schema, save, tomorrow
class Capture(sqlite3.Connection):
    def execute(self, sql, params=()):
        if params:
            statements.append((sql,params))
        return super().execute(sql,params)
statements=[]
db=Capture(":memory:")
schema(db)
save(db, run(load_day()), tomorrow())
print(json.dumps(statements))
`], {encoding:"utf8"}));
  await pg.exec(readFileSync("db/schema.sql","utf8"));
  await pg.transaction(async tx => {
    for (const [sql, params] of statements) {
      let n = 0;
      await tx.query(sql.replace(/\?/g, () => "$" + (++n)), params);
    }
  });
  const {rows} = await pg.query(readFileSync("db/tomorrow.sql","utf8"));
  assert.equal(rows.length, 7);
  assert.deepEqual(rows.map(r=>r.visit), ["V01","W02","V07","W01","V03","V02","V10"]);
  await assert.rejects(pg.query("INSERT INTO schedule SELECT service_date,technician_id,slot,'V04' FROM schedule LIMIT 1"), {code:"23505", constraint:"schedule_pkey"});
  console.log(JSON.stringify({engine:(await pg.query("SELECT version()")).rows[0].version, rows, collision:"rejected, SQLSTATE 23505"}, null, 2));
  await pg.close();
}
test().catch(error => {console.error(error); process.exitCode=1});
