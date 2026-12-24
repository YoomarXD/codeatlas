System.register(["react", "react-dom", "@grafana/data"], function (exports) {
  let React, createPortal, PanelPlugin;
  return {
    setters: [
      (m) => {
        React = m.default || m;
      },
      (m) => {
        createPortal = m.createPortal || m.default.createPortal;
      },
      (m) => {
        PanelPlugin = m.PanelPlugin;
      },
    ],
    execute() {
      function Atlas({ width, height }) {
        const params = new URLSearchParams(location.search);
        const kiosk = params.has("kiosk");
        // Alert links carry the project and node, so the diagram opens on the right place.
        const target = new URLSearchParams();
        for (const key of ["project", "node"])
          if (params.get(key)) target.set(key, params.get(key));
        const style = kiosk
          ? {
              position: "fixed",
              inset: 0,
              width: "100vw",
              height: "100dvh",
              zIndex: 1000,
              border: 0,
            }
          : { border: 0, display: "block" };
        const view = React.createElement("iframe", {
          title: "CodeAtlas",
          src: "http://127.0.0.1:8741/?" + target,
          width,
          height,
          style,
        });
        return kiosk ? createPortal(view, document.body) : view;
      }
      exports("plugin", new PanelPlugin(Atlas));
    },
  };
});
