const py = process.platform === "win32" ? "python" : "python3";

module.exports = {
  apps: [
    {
      name: "myrapgl-server",
      script: "server/myrapgl_server.py",
      interpreter: py,
      args: "--host 127.0.0.1 --port 8765",
      cwd: __dirname + "/..",
      autorestart: true,
      watch: false,
      max_memory_restart: "256M",
      env: {
        PYTHONUNBUFFERED: "1",
      },
    },
    {
      name: "myrapgl-bot-watch",
      script: "myrapgl.py",
      interpreter: py,
      args: "bot-watch --interval 2 --no-auto-promote",
      cwd: __dirname + "/..",
      autorestart: true,
      watch: false,
      max_memory_restart: "128M",
      env: {
        PYTHONUNBUFFERED: "1",
      },
    },
  ],
};
