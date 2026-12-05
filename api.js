(() => {
  const apiBase = location.protocol === "http:"
    ? `${location.origin}/api`
    : "http://127.0.0.1:8000/api";

  async function request(path, options) {
    let response;
    try {
      response = await fetch(`${apiBase}${path}`, {
        ...options,
        credentials: "same-origin",
        headers: options && options.body ? { "Content-Type": "application/json" } : undefined,
      });
    } catch (error) {
      console.error("Server database tidak dapat dihubungi.", error);
      throw new Error("Server database tidak terhubung. Jalankan server.py.");
    }

    let result;
    try {
      result = await response.json();
    } catch (error) {
      console.error("Respons server database tidak valid.", error);
      throw new Error("Respons server database tidak valid.");
    }
    if (response.status === 401 && path !== "/login") {
      window.location.href = "./login.html";
      throw new Error("Sesi berakhir. Silakan login kembali.");
    }
    if (!response.ok) {
      throw new Error(result.error || "Permintaan ke database gagal.");
    }
    return result;
  }

  function showCurrentUser() {
    const usernameLabel = document.querySelector(".dashboard-user span");
    if (!usernameLabel) return;
    request("/me")
      .then((user) => {
        usernameLabel.textContent = `${user.username.charAt(0).toLocaleUpperCase("id")}${user.username.slice(1)}`;
      })
      .catch((error) => console.error("Data user login gagal dimuat.", error));
  }

  const logoutLink = document.querySelector(".dashboard-logout");
  if (logoutLink) {
    logoutLink.addEventListener("click", async (event) => {
      event.preventDefault();
      try {
        await request("/logout", { method: "POST" });
      } catch (error) {
        console.error("Logout gagal.", error);
      }
      window.location.href = "./login.html";
    });
  }
  showCurrentUser();

  function readLegacyData() {
    return {
      addedDoctors: JSON.parse(localStorage.getItem("rsi-added-doctors") || "[]"),
      schedules: JSON.parse(localStorage.getItem("rsi-doctor-schedules") || "{}"),
      photos: JSON.parse(localStorage.getItem("rsi-doctor-photos") || "{}"),
      articles: JSON.parse(localStorage.getItem("rsi-articles") || "[]"),
    };
  }

  async function importLegacyData() {
    const data = readLegacyData();
    const hasLegacyData = Object.values(data).some((value) =>
      Array.isArray(value) ? value.length > 0 : Object.keys(value).length > 0,
    );
    if (hasLegacyData) {
      await request("/legacy-import", {
        method: "POST",
        body: JSON.stringify(data),
      });
    }
  }

  window.rsiApi = Object.freeze({
    ready: importLegacyData(),
    login: (username, password) => request("/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
    logout: () => request("/logout", { method: "POST" }),
    me: () => request("/me"),
    deleteArticle: (id) => request(`/articles/${encodeURIComponent(id)}`, { method: "DELETE" }),
    deleteDoctor: (id) => request(`/doctors/${encodeURIComponent(id)}`, { method: "DELETE" }),
    deleteReel: (id) => request(`/reels/${encodeURIComponent(id)}`, { method: "DELETE" }),
    deletePromo: (id) => request(`/promos/${encodeURIComponent(id)}`, { method: "DELETE" }),
    getArticles: () => request("/articles"),
    createArticle: (article) => request("/articles", {
      method: "POST",
      body: JSON.stringify(article),
    }),
    getDoctors: () => request("/doctors"),
    createDoctor: (doctor) => request("/doctors", {
      method: "POST",
      body: JSON.stringify(doctor),
    }),
    updateDoctor: (doctorId, doctor) => request(`/doctors/${encodeURIComponent(doctorId)}`, {
      method: "PUT",
      body: JSON.stringify(doctor),
    }),
    updateDoctorPhoto: (doctorId, photo) => request(`/doctors/${encodeURIComponent(doctorId)}/photo`, {
      method: "PUT",
      body: JSON.stringify({ photo }),
    }),
    saveSchedule: (doctorId, schedule) => request(`/schedules/${encodeURIComponent(doctorId)}`, {
      method: "PUT",
      body: JSON.stringify({ schedule }),
    }),
    getReels: () => request("/reels"),
    createReel: (reel) => request("/reels", {
      method: "POST",
      body: JSON.stringify(reel),
    }),
    mediaUrl: (path) => new URL(path, apiBase).href,
    getPromos: () => request("/promos"),
    createPromo: (promo) => request("/promos", {
      method: "POST",
      body: JSON.stringify(promo),
    }),
  });
})();
