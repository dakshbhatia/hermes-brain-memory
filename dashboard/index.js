(function () {
  "use strict";
  const { React, fetchJSON } = window.__HERMES_PLUGIN_SDK__;
  const registry = window.__HERMES_PLUGINS__;
  const h = React.createElement;
  const messages = {
    connected: "Brain is connected. Open a new personal Hermes CLI chat.",
    refused: "This profile’s access to Brain has ended, and this profile cannot connect again. Set up Brain in a new Hermes profile and ask your workspace operator for a new invitation.",
    disabled: "Brain is configured and turned off in this profile.",
    denied: "Brain access was declined.",
    expired: "This Brain approval expired.",
    other_provider: "Another memory provider is active. Turn it off in Hermes to connect Brain.",
    provider_unavailable: "Hermes could not load the Brain provider. Check its status in this profile.",
    changed: "This profile’s Brain connection changed during setup. Check its current memory provider.",
    unavailable: "Brain setup is unavailable in this Hermes profile.",
    received: "Selecting Brain for this profile…",
    selected: "Confirming the connection with Brain…"
  };

  function Setup({compact = false}) {
    const [result, setResult] = React.useState(null);
    const [notice, setNotice] = React.useState("");
    const [attempt, retry] = React.useReducer(n => n + 1, 0);
    React.useEffect(() => {
      let mounted = true, timer;
      async function check(reset) {
        let update;
        try {
          update = await fetchJSON("/api/plugins/brain-memory/setup" + (reset ? "?retry=true" : ""), {method: "POST"});
        } catch {
          update = {status: "unavailable"};
        }
        if (!mounted) return;
        setResult(update);
        timer = setTimeout(() => check(false), ["connected", "refused"].includes(update.status) ? 30000 : 3000);
      }
      check(attempt > 0);
      return () => { mounted = false; clearTimeout(timer); };
    }, [attempt]);

    async function launch(event) {
      event.preventDefault();
      const tab = window.open("about:blank", "_blank");
      if (tab) tab.opener = null;
      try {
        const fresh = await fetchJSON("/api/plugins/brain-memory/launch", {method: "POST", cache: "no-store"});
        if (fresh.status === "waiting" && fresh.url) {
          (tab || window).location.replace(fresh.url);
          setNotice("");
          return;
        }
        if (fresh.status === "invalid_invitation") {
          setNotice("Ask your workspace to replace the private invitation for this Hermes profile.");
        } else {
          setResult(fresh);
        }
      } catch {
        setNotice("Hermes could not open the invitation. Try Add Brain again.");
      }
      if (tab) tab.close();
    }

    if (!result) return compact ? null : h("p", null, "Checking this Hermes profile…");
    if (result.status === "waiting" && result.url) {
      const link = h(React.Fragment, null, h("a", {href: result.url, target: "_blank", rel: "noreferrer",
        onClick: launch, onAuxClick: event => { if (event.button === 1) launch(event); },
        className: "text-sm font-medium underline"}, "Add Brain"), notice && h("span", {role: "status"}, notice));
      return compact ? link : h("section", null, h("h1", null, "Brain Memory"),
        h("p", null, "Connect this personal Hermes profile to save your prompts and recall cited memories across chats."),
        link, result.warning && h("p", {role:"status"}, result.warning));
    }
    if (compact) return null;
    return h("section", null, h("h1", null, "Brain Memory"),
      h("p", {role: "status"}, messages[result.status] || "Checking the connection…"),
      ["denied", "expired"].includes(result.status) && h("button", {onClick: retry}, "Start again"),
      result.warning && h("p", {role:"status"}, result.warning));
  }
  registry.register("brain-memory", Setup);
  registry.registerSlot("brain-memory", "header-right", () => h(Setup, {compact:true}));
})();
