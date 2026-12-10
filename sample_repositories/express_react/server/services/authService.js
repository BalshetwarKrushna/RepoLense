const User = require('../models/User');

function login(body) {
  return User.findOne({ email: body.email });
}

module.exports = { login };
