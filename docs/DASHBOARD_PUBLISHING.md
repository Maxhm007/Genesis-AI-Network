# Genesis dashboard publishing

A change merged to `main` updates the source files, not necessarily the live dashboard. Check the [Deploy Genesis Pages workflow history](https://github.com/Maxhm007/Genesis-AI-Network/actions/workflows/deploy-team-chat-pages.yml) for the exact commit before reporting it as published.

## Check the source locally

The Pages workflow copies [`docs/status/`](status/) to the site root and publishes [`web/index.html`](../web/index.html) at `/team-chat/`. To preview the status dashboard from a checkout, run:

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory docs/status
```

Open `http://127.0.0.1:8000/#view-issues`. This previews the source, not production. The Issue Solver panel still needs internet access to read public GitHub issue counts.

## If Configure Pages fails before the build

If the run says **Get Pages site failed: Not Found** and then **Create Pages site failed: Resource not accessible by integration**, it stopped before creating an artifact. Re-running without changing the site configuration is not a fix. See [example failed run](https://github.com/Maxhm007/Genesis-AI-Network/actions/runs/48937551126).

1. A repository admin or maintainer should check [Settings → Pages](https://github.com/Maxhm007/Genesis-AI-Network/settings/pages). If publishing is intended for this repository, confirm the intended audience and select **GitHub Actions** under **Build and deployment → Source**. The repository already has a deployment workflow; no extra workflow is needed. See [GitHub’s publishing source guide](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site).
2. Check the next deployment for the exact intended commit. Verify that **Configure Pages**, **Upload Pages artifact**, and **Deploy** all succeeded, then open the URL shown by the deployment and check both the Issues tab and the team chat page.
3. If Pages source cannot be configured, record the repository setting or policy that blocked it and leave the issue open. Do not broaden the workflow token or change repository visibility to get around this error.

A passing unit-test suite or a successful repair worker does not prove a Pages deployment.
