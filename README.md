# Cockpit SteelVine

Experimental read-only inspection of a Silicon Image SiI5744 USB hardware RAID enclosure from Linux and Cockpit.

**Status: v0.1.0 — experimental.** Developed from observations of the USB communication of a working controller. No Windows DLLs, vendor executables, firmware images or raw USB captures are distributed.

## Compatibility

- Tested on Turris Omnia (ARMv7/armhf), Debian 13, kernel 6.12.118+deb13-armmp and Cockpit 337.
- USB device ID: `1a4a:1670`; SiI5744 firmware 1.1576.
- Tested with one SAFE (RAID 1) virtual volume and two 1 TB SATA disks.
- Other devices, firmware versions, RAID layouts and CPU architectures have not been tested on hardware. Only the observed two-member layout is decoded.
- The current graphical interface is in French.

## What it shows

- Controller identifier and firmware, SCSI device and USB path.
- RAID mode, virtual capacity, member status, physical disk identification.
- Raw rebuild indicators and progress records, if present.
- Timestamp, matching-response checks and raw decoded JSON.

This is a point-in-time inspection, **not a proof of mirror synchronisation, disk health or data integrity**. Degraded and progress states have been exercised with offline fixtures, not validated against live failure/rebuild states through the Cockpit module.

## Safety and limitations

Use only with the RAID **unmounted and idle**. Verify no applications, other management utilities, swap, device mappings or other hosts are accessing it. Do not mount or access the array while a query is running. The program checks local mount information, holders and swap, but cannot guarantee global exclusive access. Its advisory lock only protects cooperating processes.

The observed protocol encodes management requests via a sequence of SCSI READ(10) requests and MODE SENSE. A fixed allowlist restricts the commands to the observed information queries. There are no data-out buffers, rebuild/configuration commands, firmware updates or scheduled jobs. This does not guarantee undocumented firmware behaviour is harmless. **Use a separate backup; never test on your only copy of important data.** No automatic refresh or SMART support.

## Installation (Debian)

A prebuilt package is available: [cockpit-steelvine_0.1.0_all.deb](packages/cockpit-steelvine_0.1.0_all.deb). Download it and install it with:

```sh
sudo apt install ./cockpit-steelvine_0.1.0_all.deb
sudo systemctl enable --now cockpit.socket
```

Alternatively, install prerequisites and build the package:

```sh
sudo apt install cockpit-system cockpit-ws python3
./build-deb.sh
sudo apt install ./dist/cockpit-steelvine_0.1.0_all.deb
sudo systemctl enable --now cockpit.socket
```

Use a trusted management network or an SSH tunnel to reach Cockpit. Sign in with a user allowed to elevate privileges, activate administrative access, open **RAID SteelVine**, confirm the volume is unmounted and idle, and select **Lire l’état du RAID**.

For an SSH tunnel, replace USER and HOST with your own account and server:

```sh
ssh -N -L 9090:127.0.0.1:9090 USER@HOST
```

Then access Cockpit at localhost:9090. Keep the tunnel open. Do not expose Cockpit to the public Internet.

## Command line

Offline tests (no device required):

```sh
python3 src/steelvine_probe.py --self-test
node tests/ui-test.cjs
```

On a supported unmounted, idle device:

```sh
sudo python3 -I /usr/libexec/steelvine/steelvine_probe.py --json
```

The `--probe` option checks the MODE SENSE markers; `--status` displays decoded pages in text. The software stops on missing or ambiguous devices, unexpected markers/signatures, inconsistent duplicate responses or detected local mounts.

## Protocol observations

See [PROTOCOL.md](PROTOCOL.md) for the observed read transport and information page mapping. These are reverse-engineered observations, not an official specification.

## Removal

```sh
sudo apt remove cockpit-steelvine
```

This removes the module, not Cockpit itself or RAID data.

## Français

Module expérimental de consultation du RAID matériel Silicon Image SiI5744, intégré à Cockpit. Validé sur Debian 13 armhf avec un Turris Omnia et le firmware 1.1576. Le RAID doit rester démonté et inutilisé pendant la lecture. Aucun réglage, aucune reconstruction ni mise à jour du firmware n'est déclenché ; aucun rafraîchissement automatique. Les états dégradés et les compteurs restent à confirmer sur matériel réel. Ne pas confondre l'état déclaré par le contrôleur avec un contrôle d'intégrité ou SMART.

Projet indépendant, sans affiliation avec Silicon Image ou Lattice.

## License

[MIT](LICENSE).
