// Sends RATE requests a second whether or not they are answered, as real callers do when an API slows down.
const http = require("http");

const RATE = Number(process.env.RATE || 3);
const TARGET = process.env.TARGET || "http://tickets-api/tickets";
let counts = {};
const count = (what) => { counts[what] = (counts[what] || 0) + 1; };

function send() {
  let done = false;
  const finish = (what) => { if (!done) { done = true; count(what); } };
  // agent: false opens a connection per request, so the Service spreads them over every pod.
  const request = http.get(TARGET, {agent: false, timeout: 10000}, (response) => {
    response.on("end", () => finish(response.statusCode)).resume();
  });
  request.on("timeout", () => { finish("timeout"); request.destroy(); });
  request.on("error", (error) => finish(error.code || "error"));
}

setInterval(send, 1000 / RATE);
setInterval(() => { console.log(`rate=${RATE}/s last 15 s: ${JSON.stringify(counts)}`); counts = {}; }, 15000);
