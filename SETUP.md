# Run Aether Intelligence on your computer

This guide gets you from a fresh checkout to a chat answer with a clickable source. Docker runs the app, database, authentication, workers and local AI models. You can skip cloud accounts, API keys, Kubernetes and host installations of Python or Node.js.

## 1. Check your computer

Start Docker Desktop in Linux container mode, or use Docker Engine with the Compose v2 plugin on Linux. Use PowerShell on Windows or a terminal on macOS and Linux.

~~~sh
docker version
docker compose version
~~~

The first command should show a Docker server as well as a client. The tested Windows machine gave Docker about 8 GB of memory. Leave room for container images, build files and about 1.4 GB of AI weights. The first run needs internet access to image registries, package repositories and Hugging Face.

Leave ports 4200, 8000, 8025 and 8080 free. This guide uses local development settings. Use sample documents and a test account.

## 2. Get the project

~~~sh
git clone https://github.com/Mehdi-Lahouir/aether-intelligence.git
cd aether-intelligence
~~~

Without Git, use **Code → Download ZIP** on the [repository page](https://github.com/Mehdi-Lahouir/aether-intelligence), extract it and open a terminal in the folder containing `compose.yaml`. Run all remaining commands there.

## 3. Create local passwords

Run the command for your system. The helper creates a private `.env` file with random service passwords. If the file exists, it leaves it unchanged. Keep it out of Git and retain it while using these Docker volumes. You will create your own sign-in password in the browser.

**Windows PowerShell**

~~~powershell
docker run --rm -v "${PWD}:/work" -w /work python:3.12-slim python ops/init_env.py
~~~

**macOS or Linux**

~~~sh
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" -w /work python:3.12-slim python ops/init_env.py
~~~

## 4. Start the app

~~~sh
docker compose config --quiet
docker compose up --build -d
docker compose ps -a
~~~

Allow several minutes for the first build. Docker stores the models in a named volume. The `model-setup` and `migrate` jobs should exit with code 0. The other services should stay running. The [API readiness check](http://localhost:8000/api/v1/health/ready) should return `{"status":"ready"}`. It checks PostgreSQL and Redis. Model startup and sign-in can take longer.

## 5. Get your first cited answer

1. Open [Aether](http://localhost:4200) and choose **Create account**. Use a test address such as `reader@example.test` and a unique password.
2. Open [Mailpit](http://localhost:8025) in the same browser and follow the verification link. Mail stays on your computer. Use `localhost` throughout so the Keycloak callback matches.
3. Create an organization and a workspace. Choose **Upload** and select a plain text file containing the sentence **Annual leave is 20 days.**
4. Wait for **Ready**, then open **New chat** and ask **How many days of annual leave do I get?** Click the citation to confirm the passage.
5. To try a cross-language answer, choose **Expliquer · Français** and ask **Combien de jours de congé annuel ai-je ?** You can also choose Arabic, English or automatic language detection. Check generated answers against the source.

## 6. Stop, restart or test

~~~sh
docker compose stop
docker compose start
~~~

If you removed the containers with `docker compose down`, use `docker compose up -d` to recreate them. Avoid `down -v` because it removes the project's named volumes, including local data.

To run the optional backend checks while the stack is running, use `docker compose run --rm --build tests`. See the [API explorer](http://localhost:8000/docs) and the [optional monitoring, backup and staging guide](docs/deployment.md).

## Troubleshooting

| Symptom | What to check |
|---|---|
| Docker cannot connect | Start Docker and wait for the server section in `docker version`. |
| Compose reports a missing password | Check that the terminal is in the project root and that step 3 created `.env`. For an existing installation, restore the original credentials. |
| A port is already in use | Stop the conflicting local service and rerun step 4. Changing the web port also requires updating the login callback. |
| Login is unavailable | Check `docker compose logs --tail 50 keycloak` and wait for startup to finish. |
| Indexing stalls or explanations fail | Check `docker compose logs --tail 50 model-setup indexer multilingual writer`. After restoring connectivity or freeing disk space, rerun `docker compose up -d`. |

## Rights and reuse

Anyone may use Aether Intelligence for personal, educational or commercial purposes. The [MIT License](LICENSE) permits copying, modifying, distributing, sublicensing and selling the project's software and documentation. Keep the copyright and permission notices in all copies or substantial portions. The software comes without warranty.

Third-party models, libraries, fonts and container images retain their own licenses. Check those terms before redistributing them. You retain your rights to your own documents.
