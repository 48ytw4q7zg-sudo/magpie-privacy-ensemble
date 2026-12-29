(() => {
  const DEFAULT_PORT = 39471;
  const main = document.querySelector("main");
  const heading = document.querySelector("main strong");
  const say = (text) => { if (heading) heading.textContent = text; };

  async function registerInstalledModel() {
    const params = new URLSearchParams(location.search);
    if (params.get("setup") !== "complete") return false;
    const modelPath = params.get("modelPath") || "";
    const rawProfile = params.get("profile") || "strict";
    const profile = ["daily", "safe", "balanced", "strict"].includes(rawProfile) ? rawProfile : "strict";
    const rawRevision = params.get("revision") || "0.3.12";
    const revision = /^\d+\.\d+\.\d+$/.test(rawRevision) ? rawRevision : "0.3.12";
    const absoluteWindowsPath = /^[A-Za-z]:[\\/]/.test(modelPath) || /^\\\\[^\\]+\\[^\\]+/.test(modelPath);

    if (!absoluteWindowsPath) {
      say("安装结果中的模型路径不是有效的 Windows 绝对路径。请在安装页重试。");
      return true;
    }
    if (!window.magpie?.options?.get || !window.magpie?.options?.set) {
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
      main.replaceChildren();

      const title = document.createElement("strong");
      title.textContent = "自动安装和模型登记已完成";
      main.appendChild(title);

      const environment = document.createElement("p");
      environment.textContent = "Python 运行环境、全部依赖、AstrLink、GLiNER2、Privacy Filter 和 pf-serve 已准备就绪。";
      main.appendChild(environment);

      const registration = document.createElement("p");
      registration.textContent = "模型目录已自动写入 Magpie 插件选项。";
      main.appendChild(registration);

      const selection = document.createElement("p");
      selection.append("现在到「设置 → 隐私与安全」，选择 ");
      const selectedModel = document.createElement("b");
      selectedModel.textContent = "Privacy Ensemble · " + profile;
      selection.append(selectedModel, " 即可启用本地检测。");
      main.appendChild(selection);

      const privacy = document.createElement("p");
      privacy.textContent = "模型权重保存在本机，不会上传至本项目。";
      main.appendChild(privacy);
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
