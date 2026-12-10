const b = require('./b');

function fromA() {
  return b.fromB();
}

module.exports = { fromA };
