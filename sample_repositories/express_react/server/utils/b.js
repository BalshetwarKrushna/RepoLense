const a = require('./a');

function fromB() {
  return a.fromA();
}

module.exports = { fromB };
