const express = require('express');
const mongoose = require('mongoose');
const authRoutes = require('./routes/auth');
const userRoutes = require('./routes/users');

const app = express();
mongoose.connect(process.env.MONGODB_URI || 'mongodb://127.0.0.1:27017/sample');
app.use('/api/auth', authRoutes);
app.use('/api/users', userRoutes);
app.listen(4000);
