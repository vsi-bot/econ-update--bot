/**
 * Pemicu Econ Bot
 * ---------------
 * Membangunkan Calendar Bot di GitHub Actions tepat saat "jendela pantau" dimulai
 * (30 menit sebelum rilis data berdampak SEDANG/TINGGI). Cron GitHub tidak bisa
 * diandalkan untuk ini, sedangkan pemicu waktu Apps Script tepat dan gratis.
 *
 * Cara kerja (fungsi cekDanPicu, jalan otomatis tiap 5 menit):
 *   1. Baca rencana jendela dari repo: data/windows.json (disusun oleh jendela.py).
 *   2. Kalau sekarang berada di dalam jendela (dimulai 5 menit lebih awal) dan bot
 *      belum jalan -> picu workflow calendar.yml.
 *   3. Kalau rencana basi (> 26 jam, artinya bot tidak pernah jalan) atau tidak bisa
 *      dibaca -> picu bot paling banyak sekali per jam supaya rencananya disusun ulang.
 *   4. Selain itu tidak melakukan apa-apa.
 *
 * Pemasangan (sekali saja):
 *   1. Project Settings (ikon roda gigi) -> Script Properties -> tambah:
 *        GITHUB_TOKEN = token fine-grained (Actions: Read and write, Contents: Read-only)
 *   2. Pilih fungsi tesKoneksi -> Run. Pastikan log berakhir dengan "Koneksi OK".
 *   3. Pilih fungsi pasangPemicu -> Run. Selesai.
 *
 * Fungsi lain:
 *   hapusPemicu   mematikan pemicu otomatis
 *   picuSekarang  memaksa bot jalan satu kali (misalnya untuk tes)
 *
 * Token TIDAK PERNAH ditulis di kode ini. Simpan hanya di Script Properties.
 */

const REPO = 'vsi-bot/econ-update--bot';
const WORKFLOW = 'calendar.yml';
const BRANCH = 'main';
const PLAN_PATH = 'data/windows.json';

const INTERVAL_MENIT = 5;          // seberapa sering Apps Script mengecek
const BANGUN_AWAL_MENIT = 5;       // bangunkan bot sedikit sebelum jendela dimulai
const RENCANA_BASI_JAM = 26;       // rencana lebih tua dari ini dianggap basi
const JEDA_PICU_BASI_MENIT = 60;   // saat rencana basi, picu paling sering sekali per jam


function cekDanPicu() {
  const token = ambilToken_();
  const now = new Date();
  let plan = null;
  let alasan = '';
  let karenaBasi = false;

  try {
    plan = ambilRencana_(token);
  } catch (e) {
    console.warn('Rencana tidak terbaca: ' + e.message);
  }

  if (plan) {
    const aktif = (plan.windows || []).find(function (w) {
      const mulai = new Date(w.start).getTime() - BANGUN_AWAL_MENIT * 60000;
      return mulai <= now.getTime() && now.getTime() < new Date(w.end).getTime();
    });
    if (aktif) {
      alasan = 'jendela ' + aktif.start_wib + ' s/d ' + aktif.end_wib +
               ' (' + (aktif.events || []).slice(0, 3).join('; ') + ')';
    } else {
      const umurJam = (now.getTime() - new Date(plan.generated_at).getTime()) / 3600000;
      if (umurJam > RENCANA_BASI_JAM) {
        alasan = 'rencana basi ' + umurJam.toFixed(1) + ' jam';
        karenaBasi = true;
      }
    }
  } else {
    alasan = 'rencana tidak terbaca';
    karenaBasi = true;
  }

  if (!alasan) {
    console.log('Tidak ada jendela aktif. Tidak memicu.');
    return;
  }

  const props = PropertiesService.getScriptProperties();
  if (karenaBasi) {
    const terakhir = Number(props.getProperty('TERAKHIR_PICU_BASI') || 0);
    if (now.getTime() - terakhir < JEDA_PICU_BASI_MENIT * 60000) {
      console.log('Rencana basi, tapi sudah dipicu kurang dari ' + JEDA_PICU_BASI_MENIT + ' menit lalu.');
      return;
    }
  }

  if (adaRunAktif_(token)) {
    console.log('Bot sudah jalan atau antre (' + alasan + '). Tidak memicu.');
    return;
  }

  picu_(token);
  if (karenaBasi) props.setProperty('TERAKHIR_PICU_BASI', String(now.getTime()));
  console.log('Bot dipicu: ' + alasan);
}


/** Jalankan SEKALI untuk memasang pemicu otomatis tiap 5 menit. */
function pasangPemicu() {
  hapusPemicu();
  ScriptApp.newTrigger('cekDanPicu').timeBased().everyMinutes(INTERVAL_MENIT).create();
  console.log('Pemicu terpasang: cekDanPicu tiap ' + INTERVAL_MENIT + ' menit.');
  cekDanPicu();
}


/** Matikan pemicu otomatis. */
function hapusPemicu() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'cekDanPicu') ScriptApp.deleteTrigger(t);
  });
  console.log('Pemicu lama (kalau ada) dihapus.');
}


/** Cek token dan isi rencana TANPA memicu bot. */
function tesKoneksi() {
  const token = ambilToken_();
  const plan = ambilRencana_(token);
  console.log('Rencana disusun ' + plan.generated_at + ', sumber ' + plan.source +
              ', ' + (plan.windows || []).length + ' jendela.');
  (plan.windows || []).slice(0, 5).forEach(function (w) {
    console.log('  ' + w.start_wib + ' s/d ' + w.end_wib);
  });
  console.log('Bot sedang jalan/antre: ' + (adaRunAktif_(token) ? 'ya' : 'tidak'));
  console.log('Koneksi OK');
}


/** Paksa bot jalan satu kali sekarang. */
function picuSekarang() {
  picu_(ambilToken_());
  console.log('Bot dipicu manual.');
}


// ------------------------------------------------------------------ pembantu
function ambilToken_() {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  if (!token) throw new Error('GITHUB_TOKEN belum diisi di Project Settings -> Script Properties.');
  return token.trim();
}

function header_(token, accept) {
  return {
    'Authorization': 'Bearer ' + token,
    'Accept': accept || 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28'
  };
}

function api_(token, method, path, payload, accept) {
  const opt = { method: method, headers: header_(token, accept), muteHttpExceptions: true };
  if (payload) {
    opt.contentType = 'application/json';
    opt.payload = JSON.stringify(payload);
  }
  const res = UrlFetchApp.fetch('https://api.github.com' + path, opt);
  const code = res.getResponseCode();
  if (code === 401) throw new Error('Token ditolak (401): salah, dicabut, atau kedaluwarsa.');
  if (code === 403 || code === 404) {
    throw new Error('Akses ditolak (' + code + '): cek izin token (Actions: Read and write, ' +
                    'Contents: Read-only) dan repo ' + REPO + '. ' + res.getContentText().slice(0, 200));
  }
  if (code >= 300) throw new Error('GitHub HTTP ' + code + ': ' + res.getContentText().slice(0, 300));
  return res;
}

function ambilRencana_(token) {
  const res = api_(token, 'get', '/repos/' + REPO + '/contents/' + PLAN_PATH + '?ref=' + BRANCH,
                   null, 'application/vnd.github.raw+json');
  return JSON.parse(res.getContentText());
}

function adaRunAktif_(token) {
  const statuses = ['in_progress', 'queued', 'pending', 'waiting'];
  for (let i = 0; i < statuses.length; i++) {
    const res = api_(token, 'get', '/repos/' + REPO + '/actions/workflows/' + WORKFLOW +
                     '/runs?per_page=1&status=' + statuses[i]);
    if (JSON.parse(res.getContentText()).total_count > 0) return true;
  }
  return false;
}

function picu_(token) {
  api_(token, 'post', '/repos/' + REPO + '/actions/workflows/' + WORKFLOW + '/dispatches',
       { ref: BRANCH });
}
