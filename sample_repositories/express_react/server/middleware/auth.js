function auth(req, res, next) {
  const header = req.headers.authorization || '';
  if (!header) {
    return res.status(401).json({ error: 'missing' });
  }
  return next();
}

module.exports = auth;
