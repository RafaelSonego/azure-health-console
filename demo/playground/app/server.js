// tickets-api: every request holds memory and needs CPU, so past what one pod can serve, waiting requests fill it.
const http = require("http");

const VERSION = process.env.APP_VERSION || "1.0";
const CPU_MS = Number(process.env.CPU_MS || 100);
const HOLD_BYTES = Number(process.env.HOLD_KB || 2048) * 1024;
const MAX_WAITING = Number(process.env.MAX_WAITING || 0);  // 0: no limit, the bug the guide asks you to fix
const SLICE_MS = 5;
const waiting = [];
let working = false;

function burnCpu(ms) {
  const start = process.cpuUsage();
  for (let spent = 0; spent < ms * 1000;) {
    for (let i = 0; i < 1e5; i++) Math.sqrt(i);
    const used = process.cpuUsage(start);
    spent = used.user + used.system;
  }
}

// In short slices, so new requests are still accepted while one is worked on: they wait here, in memory.
function work(job, left) {
  if (left > 0) {
    burnCpu(SLICE_MS);
    return setImmediate(work, job, left - SLICE_MS);
  }
  job.response.end(JSON.stringify({version: VERSION, waiting: waiting.length, held: job.memory.length}) + "\n");
  setImmediate(next);
}

function next() {
  const job = waiting.shift();
  working = Boolean(job);
  if (job) work(job, CPU_MS);
}

const server = http.createServer((request, response) => {
  if (request.url === "/health") return response.end("ok\n");
  if (MAX_WAITING && waiting.length >= MAX_WAITING) {
    response.statusCode = 503;
    return response.end("busy, try again\n");
  }
  waiting.push({response, memory: Buffer.alloc(HOLD_BYTES, 1)});
  if (!working) {
    working = true;
    setImmediate(next);
  }
});

server.listen(8080, () => console.log(`tickets-api ${VERSION}: ${CPU_MS} ms of CPU and ${HOLD_BYTES / 1024} KB a request`));
setInterval(() => console.log(`waiting=${waiting.length} memory=${Math.round(process.memoryUsage().rss / 1048576)}MB`), 15000);
process.on("SIGTERM", () => server.close(() => process.exit(0)));
process.on("SIGUSR2", () => {  // scenario.sh restart-all
  console.error("FATAL: lost the connection to tickets-db:5432");
  process.exit(1);
});
