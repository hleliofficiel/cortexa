const password = process.env.CHAT_DB_PASSWORD;
if (!password) throw new Error('CHAT_DB_PASSWORD is required');
db.getSiblingDB('LibreChat').createUser({user:'chat',pwd:password,roles:[{role:'readWrite',db:'LibreChat'}]});
