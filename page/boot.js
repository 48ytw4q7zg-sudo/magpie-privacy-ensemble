(() => {
  const DEFAULT_PORT = 39471;
  const main = document.querySelector("main");
  const heading = document.querySelector("main strong");
  const say = (text) => { if (heading) heading.textContent = text; };

  async function registerInstalledModel() {
    const params = new URLSearchParams(location.search);
    if (params.get("setup") !== "complete") return false;
    const modelPath = params.get("modelPath") || "";
    const profile = params.get("profile") || "strict";
    const revision = params.get("revision") || "0.3.0";

    if (!modelPath || !window.magpie?.options?.get || !window.magpie?.options?.set) {
      say("模型已下载，但当前 Magpie 版本不能自动登记模型。请升级 Magpie 后重新打开插件页面。");
      return true;
    }

    try {
      await window.magpie.ready;
      const current = await window.magpie.options.get() || {};
      const existing = Array.isArray(current.models) ? current.models : [];
      const entry = {
        id: "privacy-ensemble",
        name: "Privacy Ensemble · " + profile,
        path: modelPath,
        revision,
        minScore: 0.5
      };
      const alreadyRegistered = existing.some((item) =>
        item && item.id === entry.id && item.path === entry.path &&
        item.revision === entry.revision && item.name === entry.name &&
        Number(item.minScore) === entry.minScore
      );

      if (!alreadyRegistered) {
        const models = existing.filter((item) => item && item.id !== entry.id);
        models.push(entry);
        await window.magpie.options.set({ ...current, models });
      }

      history.replaceState(null, "", location.pathname);
      main.innerHTML =
        "<strong>自动安装和模型登记已完成</strong>" +
        "<p>Python 运行环境、全部依赖、AstrLink、GLiNER2、Privacy Filter 和 pf-serve 已准备就绪。</p>" +
        "<p>模型目录已自动写入 Magpie 插件选项。</p>" +
        "<p>现在到「设置 → 隐私与安全」，选择 <b>Privacy Ensemble · " + profile +
        "</b> 即可启用本地检测。</p>" +
        "<p>模型权重保存在本机，不会上传至本项目。</p>";
    } catch (error) {
      say("模型已安装，但自动写入 Magpie 插件选项失败。");
      const details = document.createElement("p");
      details.textContent = String(error?.message || error) + "；模型路径：" + modelPath;
      main.appendChild(details);
    }
    return true;
  }

  async function openInstaller() {
    try {
      await window.magpie?.ready;
      const options = await window.magpie?.options?.get?.().catch(() => ({}));
      const n = Number(options?.port);
      const port = Number.isInteger(n) && n > 0 && n < 65536 ? n : DEFAULT_PORT;
      const service = typeof window.magpie?.service === "string" ? window.magpie.service : "";
      const base = service
        ? (service.endsWith("/") ? service : service + "/")
        : "http://127.0.0.1:" + port + "/";
      const target = new URL("setup", base);
      target.searchParams.set("returnTo", location.href);
      location.replace(target.href);
    } catch (error) {
      say("无法连接本机自动安装服务：" + String(error?.message || error));
    }
  }

  registerInstalledModel().then((done) => {
    if (!done) openInstaller();
  });
})();
