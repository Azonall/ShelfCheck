# ShelfCheck on Unraid

Use Unraid's built-in **Docker** tab. The GitHub image includes the app, dependencies and starter catalogue. Only Docker needs GitHub credentials. Anyone on your network who can reach ShelfCheck can edit the library, so keep it on your trusted LAN.

**Moving from the old ZIP or Compose setup?** Stop the old stack, disable its automatic restart and back up `/mnt/user/appdata/shelfcheck/data` before continuing. Keep that data directory. The new image already contains `/app`, so leave the old app folder unmapped. Run only one instance against the library.

## 1. Sign in to GitHub Container Registry

While signed in as Azonall, [create a classic token with only read:packages selected](https://github.com/settings/tokens/new?scopes=read:packages&description=ShelfCheck%20Unraid). Choose an expiry and keep it in a password manager. This lets Docker [pull the private image from GitHub](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).

Open **Terminal** in Unraid's web interface and run

```sh
docker login ghcr.io -u Azonall
```

Paste the token at the **Password** prompt and press Enter. The terminal hides what you type. Wait for **Login Succeeded**. Keep the token out of the app template, scripts and chat.

## 2. Add the ShelfCheck template once

Start the array and Docker service. Paste this entire block into the Unraid terminal. It pulls the image, reads its [template](my-ShelfCheck.xml) and places it in [Unraid's user templates folder](https://forums.unraid.net/topic/197984-custom-apps-repository/). It preserves existing data and template settings.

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

## 3. Start ShelfCheck

1. Open **Docker → Add Container**. In **Template**, choose **ShelfCheck** under user templates. Refresh the page if it was already open.
2. Check the host port and library path below, then click **Apply**. Change only the host port if 8092 is busy.
3. Enable **Autostart** on the Docker tab. Click the ShelfCheck icon and choose **WebUI**, or visit `http://YOUR-UNRAID-IP:8092/`.

If you prefer to enter the settings yourself, use **Add Container** with these values after signing in.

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
3. If the status says **not available** for the private image, turn on **Advanced View** and choose [Force Update](https://forums.unraid.net/topic/198767-private-docker-images-on-private-registry/) for ShelfCheck. If access is denied after a reboot or token expiry, repeat step 1 of the installation with a valid token and try again.
4. Open **WebUI** and check your library. The container is replaced and your mounted data stays in place.

To roll back, edit the container's Repository to use `ghcr.io/azonall/shelfcheck:sha-<full-commit-sha>` from a previous successful build and click **Apply**. Restore a compatible data backup if needed. Switch back to `:latest` to resume normal updates.
