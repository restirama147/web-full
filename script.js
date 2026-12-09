const API_BASE = window.RSI_API_BASE || "api";
const FALLBACK_PHOTO = "assets/dokter.png";
const LOAD_ERROR = "Data belum dapat dimuat. Pastikan server berjalan";

async function getJSON(path) {
  const response = await fetch(API_BASE + path, { headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error("HTTP " + response.status);
  return response.json();
}

// Semua teks dari database di-escape sebelum masuk innerHTML (cegah XSS)
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function mediaUrl(path) {
  return new URL(path.replace(/^\//, ""), new URL(API_BASE, document.baseURI)).href;
}

function specLabel(specialty) {
  return /^spesialis/i.test(specialty) ? specialty : "Spesialis " + specialty;
}

// ===== Data dokter & jadwal: diambil dari database lewat /api/doctors =====
let doctors = [];
const EMPTY_TEXT = "Dokter tidak ditemukan. Coba kata kunci lain.";
const list = document.getElementById("docs");
const empty = document.getElementById("empty");
const detail = document.getElementById("doctorDetail");

const doctorPrev = document.getElementById("doctorPrev");
const doctorNext = document.getElementById("doctorNext");

let currentDoctor = null;

function render(q = "") {
  const f = doctors.filter(d =>
    (d.name + " " + d.spec).toLowerCase().includes(q.toLowerCase())
  );

  list.innerHTML = f.map(d => `
    <button class="card doc" type="button" data-index="${doctors.indexOf(d)}">
      <img src="${esc(d.photo)}" alt="${esc(d.name)}" loading="lazy" onerror="this.onerror=null;this.src='${FALLBACK_PHOTO}'">
      <h3>${esc(d.name)}</h3>
      <span>${esc(d.spec)}</span>
      <small class="doctor-hint">Lihat jadwal praktik</small>
    </button>
  `).join("");

  empty.textContent = EMPTY_TEXT;
  empty.style.display = f.length ? "none" : "block";

  // Reset posisi slider ketika pencarian berubah
  list.scrollLeft = 0;

  // Tutup detail dokter sebelumnya
  detail.hidden = true;
  currentDoctor = null;

  updateDoctorButtons();
}

function updateDoctorButtons() {
  const maxScroll = list.scrollWidth - list.clientWidth;

  doctorPrev.disabled = list.scrollLeft <= 0;
  doctorNext.disabled = list.scrollLeft >= maxScroll - 2;
}

// Geser satu kartu dokter
function moveDoctor(direction) {
  const card = list.querySelector(".doc");
  if (!card) return;

  const gap = 20;
  const amount = card.offsetWidth + gap;

  list.scrollBy({
    left: direction * amount,
    behavior: "smooth"
  });
}

doctorPrev.addEventListener("click", () => moveDoctor(-1));
doctorNext.addEventListener("click", () => moveDoctor(1));

list.addEventListener("scroll", updateDoctorButtons);

// Klik kartu dokter untuk melihat jadwal
list.addEventListener("click", e => {
  const card = e.target.closest(".doc");
  if (!card) return;

  const doctor = doctors[Number(card.dataset.index)];
  currentDoctor = doctor;

  const practiceDays = (doctor.schedule || []).filter(day => day.sessions && day.sessions.length);

  detail.innerHTML = `
    <div class="doctor-detail-header">
      <div>
        <span class="eyebrow">JADWAL PRAKTIK</span>
        <h3>${esc(doctor.name)}</h3>
        <p>${esc(doctor.spec)}</p>
      </div>

      <button class="doctor-close" type="button" aria-label="Tutup jadwal">
        &times;
      </button>
    </div>

    <div class="doctor-schedule">
      ${
        practiceDays.length
          ? practiceDays.map(day => `
              <div class="schedule-day">
                <strong>${esc(day.day.slice(0, 3))}</strong>
                <span>${day.sessions.map(x => esc(x.start) + "–" + esc(x.end)).join(", ")}</span>
              </div>
            `).join("")
          : `<p>Jadwal praktik belum tersedia.</p>`
      }
    </div>
  `;

  detail.hidden = false;

  detail.querySelector(".doctor-close").addEventListener("click", () => {
    detail.hidden = true;
    currentDoctor = null;
  });
});

// Pencarian dokter
document.getElementById("q").addEventListener("input", e => {
  render(e.target.value);
});

async function loadDoctors() {
  list.innerHTML = '<p class="data-msg">Memuat data dokter…</p>';
  empty.style.display = "none";
  try {
    const data = await getJSON("/doctors");
    doctors = data.map(d => ({
      id: d.id,
      name: d.name,
      spec: specLabel(d.specialty),
      photo: d.photo || FALLBACK_PHOTO,
      schedule: d.schedule,
    }));
    render(document.getElementById("q").value);
  } catch (error) {
    console.error("Gagal memuat dokter.", error);
    list.innerHTML = "";
    empty.textContent = LOAD_ERROR;
    empty.style.display = "block";
  }
}

loadDoctors();

window.addEventListener("resize", updateDoctorButtons);
// ===== Slider hero =====
const imgs = [...document.querySelectorAll(".slider img")], dots = document.getElementById("dots");
let i = 0, timer;
imgs.forEach((_, n) => { const b = document.createElement("button"); b.setAttribute("aria-label", "Slide " + (n + 1)); b.onclick = () => { go(n); restart(); }; dots.appendChild(b); });
function go(n) { i = n; imgs.forEach((m, k) => m.classList.toggle("on", k === n)); [...dots.children].forEach((b, k) => b.classList.toggle("on", k === n)); }
function restart() { clearInterval(timer); if (!matchMedia("(prefers-reduced-motion: reduce)").matches) timer = setInterval(() => go((i + 1) % imgs.length), 5000); }
go(0); restart();

// ===== Menu mobile =====
const burger = document.getElementById("burger"), menu = document.getElementById("menu");
burger.addEventListener("click", () => { const o = menu.classList.toggle("open"); burger.setAttribute("aria-expanded", o); });
menu.addEventListener("click", e => { if (e.target.tagName === "A") menu.classList.remove("open"); });

// Promo Slider
document.addEventListener("DOMContentLoaded", function () {
  const promoTrack = document.getElementById("promoTrack");
  const promoNext = document.getElementById("promoNext");
  const promoPrev = document.getElementById("promoPrev");

  if (!promoTrack || !promoNext || !promoPrev) {
      console.error("Elemen promo tidak ditemukan");
      return;
  }

  function geserPromo(direction) {
      const card = promoTrack.querySelector(".promo");

      if (!card) return;

      const gap = 20;
      const scrollAmount = card.offsetWidth + gap;

      promoTrack.scrollBy({
          left: direction * scrollAmount,
          behavior: "smooth"
      });
  }

  promoNext.addEventListener("click", function () {
      geserPromo(1);
  });

  promoPrev.addEventListener("click", function () {
      geserPromo(-1);
  });
});

const galleryTrack = document.getElementById("galleryTrack");
const galleryPrev = document.getElementById("galleryPrev");
const galleryNext = document.getElementById("galleryNext");

function moveGallery(direction) {
  const group = galleryTrack.querySelector(".gallery-group");
  if (!group) return;

  const amount = group.offsetWidth + 24;
  const maxScroll = galleryTrack.scrollWidth - galleryTrack.clientWidth;

  const target = Math.max(
    0,
    Math.min(galleryTrack.scrollLeft + direction * amount, maxScroll)
  );

  galleryTrack.scrollTo({
    left: target,
    behavior: "smooth"
  });
}

// Tombol galeri belum ada di index.html; jangan sampai error menghentikan script di bawahnya
if (galleryPrev && galleryNext && galleryTrack) {
  galleryPrev.addEventListener("click", () => moveGallery(-1));
  galleryNext.addEventListener("click", () => moveGallery(1));
}

// ===== Reels: video diambil dari database lewat /api/reels =====
async function loadReels() {
  const box = document.getElementById("reelsList");
  if (!box) return;
  try {
    const reels = await getJSON("/reels");
    if (!reels.length) {
      box.innerHTML = '<p class="data-msg">Belum ada reels.</p>';
      return;
    }
    box.innerHTML = reels.slice(0, 8).map(reel => `
      <div class="reel">
        <video src="${esc(mediaUrl(reel.videoPath))}" controls playsinline preload="metadata"
          aria-label="${esc(reel.title)}"></video>
        <span class="reel-title">${esc(reel.title)}</span>
      </div>
    `).join("");
  } catch (error) {
    console.error("Gagal memuat reels.", error);
    box.innerHTML = `<p class="data-msg">${esc(LOAD_ERROR)}</p>`;
  }
}

// ===== Promo: banner diambil dari database lewat /api/promos =====
async function loadPromos() {
  const track = document.getElementById("promoTrack");
  if (!track) return;
  try {
    const promos = await getJSON("/promos");
    if (!promos.length) {
      track.innerHTML = '<p class="data-msg">Belum ada promo.</p>';
      return;
    }
    track.innerHTML = promos.map(p => `
      <article class="card promo">
        <img src="${esc(mediaUrl(p.bannerPath))}" alt="Promo ${esc(p.title)}" loading="lazy">
        <div class="promo-info">
          <h3>${esc(p.title)}</h3>
          <small>Berlaku sampai ${formatDate(p.endDate)}</small>
        </div>
      </article>
    `).join("");
  } catch (error) {
    console.error("Gagal memuat promo.", error);
    track.innerHTML = `<p class="data-msg">${esc(LOAD_ERROR)}</p>`;
  }
}

// ===== Artikel: diambil dari database lewat /api/articles =====
let articles = [];
const articleList = document.getElementById("articleList");
const articleDialog = document.getElementById("articleDialog");
const articleContent = document.getElementById("articleContent");

function formatDate(isoDate) {
  const date = new Date(isoDate + "T00:00:00");
  return isNaN(date) ? esc(isoDate) : date.toLocaleDateString("id-ID", { day: "numeric", month: "long", year: "numeric" });
}

function excerpt(text, max = 140) {
  const plain = String(text || "").replace(/\s+/g, " ").trim();
  return plain.length > max ? plain.slice(0, max).trimEnd() + "…" : plain;
}

async function loadArticles() {
  if (!articleList) return;
  try {
    articles = await getJSON("/articles");
    if (!articles.length) {
      articleList.innerHTML = '<p class="data-msg">Belum ada artikel.</p>';
      return;
    }
    articleList.innerHTML = articles.slice(0, 6).map((a, index) => `
      <button class="card article" type="button" data-index="${index}">
        ${a.cover ? `<img src="${esc(a.cover)}" alt="" loading="lazy">` : ""}
        <div class="article-info">
          <small>${formatDate(a.date)}</small>
          <h3>${esc(a.title)}</h3>
          <p>${esc(excerpt(a.body))}</p>
          <span class="article-more">Baca selengkapnya</span>
        </div>
      </button>
    `).join("");
  } catch (error) {
    console.error("Gagal memuat artikel.", error);
    articleList.innerHTML = `<p class="data-msg">${esc(LOAD_ERROR)}</p>`;
  }
}

if (articleList && articleDialog) {
  articleList.addEventListener("click", e => {
    const card = e.target.closest(".article");
    if (!card) return;
    const a = articles[Number(card.dataset.index)];
    if (!a) return;
    articleContent.innerHTML = `
      ${a.cover ? `<img class="article-cover" src="${esc(a.cover)}" alt="">` : ""}
      <small>${formatDate(a.date)}</small>
      <h3 id="articleDialogTitle">${esc(a.title)}</h3>
      ${String(a.body || "").split(/\n{2,}/).map(p => `<p>${esc(p).replace(/\n/g, "<br>")}</p>`).join("")}
    `;
    articleDialog.showModal();
    articleDialog.scrollTop = 0;
  });
  document.getElementById("articleClose").addEventListener("click", () => articleDialog.close());
  articleDialog.addEventListener("click", e => { if (e.target === articleDialog) articleDialog.close(); });
}

loadReels();
loadArticles();
loadPromos();