"use strict";
const $ = id => document.getElementById(id);
const states = {
  both_online_no_rebuild_flag: ["Deux membres en ligne — aucune reconstruction signalée", "good"],
  member_offline: ["Au moins un membre hors ligne", "bad"],
  rebuild_flag_reported: ["Reconstruction signalée par le contrôleur", ""],
  progress_records_present: ["Enregistrements de progression présents", ""],
  unknown: ["État non interprétable", ""]
};
const fmt = n => Number.isSafeInteger(n) && n >= 0
  ? new Intl.NumberFormat("fr-FR", {maximumFractionDigits:2}).format(n / 1e9) + " Go" : "Inconnue";
function element(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
function display(data) {
  if (data.schema_version !== 1 || !data.raid || !data.controller ||
      !data.device || !Array.isArray(data.disks) || data.disks.length !== 2 ||
      !Array.isArray(data.raid.progress_records) ||
      !["0","2","3","5"].every(p => data.page_checks?.[p]?.matching_responses === true) ||
      !Number.isFinite(Date.parse(data.timestamp))) {
    throw new Error("Réponse JSON non reconnue ou incomplète.");
  }
  const r = data.raid, c = data.controller;
  const state = Object.hasOwn(states,r.state) ? states[r.state] : states.unknown;
  $("status").textContent = state[0]; $("status").className = "status " + state[1];
  $("stamp").textContent = new Date(data.timestamp).toLocaleString("fr-FR");
  $("mode").textContent = r.mode === "SAFE" && r.level === 1 ? "SAFE / RAID 1" : "Inconnu";
  $("capacity").textContent = fmt(r.capacity_bytes);
  $("members").textContent = data.disks.every(d => typeof d.online === "boolean")
    ? data.disks.filter(d => d.online).length + " / 2" : "Inconnu";
  $("disks").replaceChildren();
  for (const d of data.disks) {
    const card = element("article", undefined, "disk");
    card.append(element("h3", "Disque " + d.slot),
      element("p", d.online === true ? "En ligne" : d.online === false ? "Hors ligne" : "État inconnu",
        "state " + (d.online === true ? "good-text" : d.online === false ? "bad-text" : "warn-text")),
      element("p", d.identified ? d.model : "Identification non confirmée"),
      element("p", d.identified ? d.serial : "—", "sub"),
      element("p", fmt(d.capacity_bytes)),
      element("p", d.need_rebuild_raw === 0 ? "Reconstruction non signalée" :
        "Indicateur de reconstruction : " + d.need_rebuild_raw,
        d.need_rebuild_raw === 0 ? "sub" : "warn-text"));
    $("disks").append(card);
  }
  $("controller").replaceChildren();
  for (const [k,v] of [
    ["Identifiant",c.identifier],["Firmware",c.firmware || c.firmware_code],
    ["USB",c.usb_id],["Chemin USB",data.device.usb_path],
    ["Périphérique SCSI",data.device.sg],["Volume",data.device.block],
    ["Réponses","4 pages, doubles lectures concordantes"]]) {
    $("controller").append(element("dt",k),element("dd",String(v ?? "—")));
  }
  $("progress").replaceChildren();
  if (r.progress_records.length === 0) {
    $("progress").append(element("p","Aucun enregistrement de progression fourni."));
  }
  for (const rec of r.progress_records) {
    const row = element("div");
    row.append(element("p","Entrée " + rec.slot + " · type brut " + rec.operation_raw));
    if (Number.isFinite(rec.counter_percent) && rec.counter_percent >= 0 && rec.counter_percent <= 100) {
      const p = element("progress");
      p.max = 100; p.value = rec.counter_percent;
      p.setAttribute("aria-label","Compteur de progression");
      row.append(p, element("p", rec.counter_percent + " % (compteur brut)"));
    }
    $("progress").append(row);
  }
  $("progress").append(element("p","Ces compteurs ne prouvent pas une activité en cours. SMART et intégrité non testés.","sub"));
  $("raw").textContent = JSON.stringify(data,null,2);
  $("results").hidden = false;
}
let busy = false;
$("confirm").addEventListener("change", () => { $("read").disabled = busy || !$("confirm").checked; });
$("read").addEventListener("click", async () => {
  if (busy || !$("confirm").checked) return;
  busy = true;
  $("confirm").checked = false; $("confirm").disabled = true;
  $("read").disabled = true; $("results").hidden = true;
  $("message").className = ""; $("message").textContent = "Lecture en cours… Ne pas monter le RAID.";
  try {
    const output = await cockpit.spawn(
      ["/usr/bin/python3","-I","/usr/libexec/steelvine/steelvine_probe.py","--json"],
      {superuser:"require",err:"message"});
    display(JSON.parse(output));
    $("message").textContent = "Lecture terminée. Résultat daté ci-dessous.";
  } catch (err) {
    $("results").hidden = true;
    $("message").className = "error";
    $("message").textContent = "Lecture interrompue : " + (err?.message || String(err)) +
      " — Vérifier le montage, le branchement et les droits administrateur.";
  } finally {
    busy = false; $("confirm").disabled = false; $("read").disabled = true;
  }
});
