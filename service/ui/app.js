(() => {
  const token = document.querySelector('meta[name="setup-token"]')?.content || "";
  const returnTo = document.querySelector('meta[name="setup-return"]')?.content || "";
  const $ = (id) => document.getElementById(id);
  const bar = $("bar");
  const title = $("state-title");
  const percent = $("percent");
  const message = $("message");
  const error = $("error");
  const logs = $("logs");
  const count = $("log-count");
  const retry = $("retry");
  let redirected = false;
  let lastState = "";

  const api = async (path, method = "GET", body) => {
    const response = await fetch(new URL(path, location.href), {
      method,
      cache: "no-store",
      headers: {
        "accept": "application/json",
        "x-magpie-privacy-setup": token,
        ...(body ? { "content-type": "application/json" } : {})
      },
      body: body ? JSON.stringify(body) : undefined
    });
    const data = await response.json();
    if (!response.ok || data.ok === false) throw new Error(data.error || "Request failed (" + response.status + ")");
    return data;
  };

  function redirectToPlugin(state) {
    if (redirected || !returnTo || !state.modelPath) return;
    redirected = true;
    const destination = new URL(returnTo);
    destination.searchParams.set("setup", "complete");
    destination.searchParams.set("modelPath", state.modelPath);
    destination.searchParams.set("profile", state.profile || "strict");
    destination.searchParams.set("revision", state.revision || "0.3.8");
    location.replace(destination.href);
  }

  function render(state) {
    const labels = {
      idle: "等待启动",
      running: "正在自动安装",
      success: "全部安装完成",
      ready: "检测到已有完整安装",
      error: "安装遇到问题",
      cancelled: "安装已取消"
    };
    title.textContent = labels[state.status] || "正在准备";
    const pct = Math.max(0, Math.min(100, Number(state.progress) || 0));
    bar.style.width = pct + "%";
    percent.textContent = pct + "%";
    message.textContent = state.message || "正在准备…";
    error.hidden = !state.error;
    error.textContent = state.error || "";
    retry.hidden = state.status !== "error" && state.status !== "cancelled";
    const items = Array.isArray(state.logs) ? state.logs : [];
    logs.textContent = items.slice(-80).join("\n") || "等待安装器输出…";
    count.textContent = items.length + " 条";
    if (state.status === "success" || state.status === "ready") redirectToPlugin(state);
    lastState = state.status;
  }

  async function poll() {
    try {
      const state = await api("api/status");
      render(state);
    } catch (e) {
      message.textContent = "无法读取安装状态：" + String(e.message || e);
    }
  }

  retry.addEventListener("click", async () => {
    retry.disabled = true;
    try {
      await api("api/retry", "POST", { returnTo, profile: "strict", accelerator: "auto" });
      await poll();
    } catch (e) {
      error.hidden = false;
      error.textContent = String(e.message || e);
    } finally {
      retry.disabled = false;
    }
  });

  poll();
  setInterval(() => {
    if (lastState !== "success" && lastState !== "ready") poll();
  }, 1200);
})();
