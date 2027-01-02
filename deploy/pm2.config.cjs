// Starts the KGEC paper service under pm2: pm2 start deploy/pm2.config.cjs
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const python = process.platform === "win32" ? "Scripts/python.exe" : "bin/python";
const args = ["run"];
if (process.env.KGEC_SECRETS) args.push("--secrets", process.env.KGEC_SECRETS);

module.exports = {
  apps: [
    {
      name: "kgec-papers",
      script: path.join(root, "deploy/service.py"),
      args,
      interpreter: path.join(root, ".venv", python),
      cwd: root,
      // One process only: authors' papers are in local SQLite files.
      instances: 1,
      exec_mode: "fork",
      restart_delay: 5000,
      max_restarts: 10,
    },
  ],
};
