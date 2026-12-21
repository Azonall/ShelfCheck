# ShelfCheck on Unraid

Use Unraid's built-in **Docker** tab. The GitHub image includes the app and its dependencies. It contains no library data: a new install starts empty and your data lives in the data folder. With the container package set to **Public**, Unraid can install and update ShelfCheck without a GitHub account or token. Set Household password (SHELFCHECK_PASSWORD) before starting. Add this variable to existing containers. Use username shelfcheck. Keep the port private and use HTTPS for remote access.

**Moving from the old ZIP or Compose setup?** Stop the old stack, disable its automatic restart and back up `/mnt/user/appdata/shelfcheck/data` before continuing. Keep that data directory. The new image already contains `/app`, so leave the old app folder unmapped. Run only one instance against the library.

**Already using the GitHub image?** Keep your existing container and skip to [Update ShelfCheck](#update-shelfcheck). The image name and data path stay the same.

## 1. Add the ShelfCheck template once

Start the array and Docker service. Open **Terminal** in Unraid and paste the entire block below. It pulls the image, reads its [template](my-ShelfCheck.xml) and places it in [Unraid's user templates folder](https://forums.unraid.net/topic/197984-custom-apps-repository/). It preserves existing data and template settings.

```sh
(
  set -eu
  data=/mnt/user/appdata/shelfcheck/data
  templates=/boot/config/plugins/dockerMan/templates-user
  image=ghcr.io/azonall/shelfcheck:latest
  xml=$(docker run --rm --pull=always --network none "$image" cat /app/unraid/my-ShelfCheck.xml)
  test -n "$xml"
  mkdir -p "$templates"
  if [ ! -d "$data" ]; then
    install -d -o 99 -g 100 -m 0775 "$data"
  fi
  if [ ! -e "$templates/my-ShelfCheck.xml" ]; then
    printf '%s\n' "$xml" > "$templates/my-ShelfCheck.xml"
  fi
  echo "Ready. Open Docker > Add Container and select ShelfCheck."
)
```

For a fresh library, leave the new data directory empty. To move a Mac library, stop the Mac app and copy the contents of its `data` folder into the empty Unraid data directory before starting ShelfCheck. The container runs as UID 99 and GID 100 and needs write access to the directory. The Mac and server libraries are independent.

## 2. Start ShelfCheck

1. Open **Docker → Add Container**. In **Template**, choose **ShelfCheck** under user templates. Refresh the page if it was already open.
2. Check the host port and library path below, then click **Apply**. Change only the host port if 8092 is busy.
3. Enable **Autostart** on the Docker tab. Click the ShelfCheck icon and choose **WebUI**, or visit `http://YOUR-UNRAID-IP:8092/`.

If you prefer to enter the settings yourself, use **Add Container** with these values.

| Setting | Value |
| --- | --- |
| Name | `ShelfCheck` |
| Repository | `ghcr.io/azonall/shelfcheck:latest` |
| Network | Bridge |
| Port | Host `8092` → container `8092` TCP |
| Path | Host `/mnt/user/appdata/shelfcheck/data` → container `/data`, read/write |
| WebUI (Advanced View) | `http://[IP]:[PORT:8092]/` |
| Extra Parameters (Advanced View) | `--read-only --cap-drop=ALL --security-opt=no-new-privileges:true` |

## Update ShelfCheck

When app changes reach `main`, [GitHub Actions](https://github.com/Azonall/ShelfCheck/actions/workflows/container.yml) builds the Linux AMD64 image, tests it and publishes the successful build as `latest`. You choose when to update your server.

1. Back up the data folder with ShelfCheck stopped before a major update.
2. In [Unraid's Docker tab](https://docs.unraid.net/go/docker-management/), click **Check for Updates**, then apply the available ShelfCheck update.
3. If the status says **not available**, turn on **Advanced View** and choose [Force Update](https://forums.unraid.net/topic/198767-private-docker-images-on-private-registry/) for ShelfCheck.
4. Open **WebUI** and check your library. The container is replaced and your mounted data stays in place.

To roll back, edit the container's Repository to use `ghcr.io/azonall/shelfcheck:sha-<full-commit-sha>` from a previous successful build and click **Apply**. Restore a compatible data backup if needed. Switch back to `:latest` to resume normal updates.

## Check anonymous access

To test the download without using any saved login or changing a running container, paste this into the Unraid terminal.

```sh
(
  set -eu
  config=$(mktemp -d)
  trap 'rm -rf -- "$config"' EXIT
  docker --config "$config" pull ghcr.io/azonall/shelfcheck:latest
)
```

If this succeeds but normal pulls fail, check for expired credentials. Only run `docker logout ghcr.io` if this host does not need that login for other private GitHub images.

If GitHub denies the anonymous pull, the owner can open the [ShelfCheck package](https://github.com/Azonall/ShelfCheck/pkgs/container/shelfcheck) and check **Package settings → Danger Zone → Change visibility**. [GitHub allows anonymous downloads of public container packages](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility). Making a package public is irreversible. Keep the repository private. The image exposes the bundled Python, web files and starter catalogue to anyone who downloads it. Your personal records stay in the mounted data directory.

## Optional notifications in v1.4.0

In Docker → ShelfCheck → Edit, add each setting below as a **Variable**. Use the exact key shown. Apply changes, then open ShelfCheck → Settings → Readers & notifications and select the channels you want. Leave both off to keep alerts in the app.

- For email set `SHELFCHECK_SMTP_HOST`, `SHELFCHECK_SMTP_FROM` and `SHELFCHECK_EMAIL_TO` (one household destination). The server must support STARTTLS. `SHELFCHECK_SMTP_PORT` defaults to 587. If required set `SHELFCHECK_SMTP_USER` and `SHELFCHECK_SMTP_PASSWORD` using a provider app password. Mask the password.
- For phone alerts install ntfy and subscribe to a new random topic on ntfy.sh. Set `SHELFCHECK_NTFY_TOPIC` to the same topic, using 16–64 letters, numbers, underscores or hyphens. Generate a long random value in a password manager. Mask this variable. Anyone who knows the topic can subscribe or publish. This third-party service receives the titles and prices. Leave disabled if that is unsuitable.

The app checks about every ten minutes. Releases are for followed, unowned books due today. Deal notifications require **Alert me on deals** for that ISBN. Each channel gets each release or distinct discounted price at most once per day under normal operation. Check container logs for delivery errors. Changing readers does not change household alert preferences.
