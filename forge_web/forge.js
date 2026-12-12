(() => {
  const element = id => document.getElementById("forge-" + id);
  const fields = element("custom-fields");
  const results = element("results");
  const status = element("status");
  const exportButton = element("export");
  let report;

  function node(tag, label, className) {
    const el = document.createElement(tag);
    if (label !== undefined) el.textContent = label;
    if (className) el.className = className;
    return el;
  }

  function table(headers, rows) {
    const wrap = node("div", undefined, "forge-table");
    const table = node("table");
    const head = table.createTHead().insertRow();
    headers.forEach(header => head.append(node("th", header)));
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      row.forEach(value => tr.append(node("td", value)));
    }
    wrap.append(table);
    return wrap;
  }

  function project() {
    const request = {example: element("project").value === "example", models: element("models").value,
      stress: element("stress").checked, seed: Number(element("seed").value)};
    if (request.example) return request;
    request.problem = element("problem").value;
    request.reference = element("reference").value;
    request.candidates = [1, 2, 3].map(i => element("candidate-" + i).value).filter(code => code.trim());
    request.domain = Object.fromEntries(["min_n", "max_n", "min_value", "max_value"]
      .map(key => [key, Number(element(key).value)]));
    try {
      request.samples = JSON.parse(element("samples").value || "[]");
    } catch {
      throw new Error("Existing cases must be a JSON list of integer arrays.");
    }
    return request;
  }

  function render(data) {
    const groupNames = {samples: "Existing tests", targeted: "Targeted tests",
      random: "Seeded random", stress: "Stress"};
    const output = [node("h3", "Test effectiveness"), table(["Suite", "Cases", "Candidates caught"],
      Object.entries(data.groups).map(([key, group]) =>
        [groupNames[key], group.tests, group.detected.length + " / " + group.candidates]))];
    output.push(node("p", "Seed " + data.seed + " · " + (data.elapsed_ms / 1000).toFixed(2) +
      " s verification · " + data.unverified_cases + " cases without a usable reference output."));
    if (data.survivors.length) output.push(node("p", "No failure observed for " + data.survivors.join(", ") + "."));
    if (data.model_roles.length) {
      output.push(node("h3", "Model contributions"));
      output.push(table(["Assignment", "Model", "Result"], data.model_roles.map(role => [
        role.role, role.route ? role.route.provider + " / " + role.route.model : "—",
        role.status + (role.valid_proposals === undefined ? "" : " · " + role.valid_proposals + " valid proposals")
      ])));
    }
    output.push(node("h3", "Counterexamples"));
    if (!data.counterexamples.length) output.push(node("p", "No output mismatch was reduced. See the individual verdicts below."));
    for (const failure of data.counterexamples) {
      const card = node("section", undefined, "forge-finding");
      const input = failure.input.slice(0, 18).join(", ") + (failure.input.length > 18 ? ", …" : "");
      card.append(node("h4", failure.candidate), node("p", failure.intent),
        node("pre", "Input [" + input + "]\nExpected " + failure.expected.slice(0, 300) +
          "\nObserved " + failure.actual.slice(0, 300)),
        node("p", failure.original_length + " → " + failure.input.length + " values · " +
          failure.probes + " reduction attempts"));
      output.push(card);
    }
    const details = node("details");
    details.append(node("summary", "Individual test verdicts"), table(["Suite", "Input", "Test intent", ...data.candidates],
      data.cases.map(row => [groupNames[row.group],
        "[" + row.input.slice(0, 7).join(", ") + (row.input.length > 7 ? ", …" : "") + "]",
        row.intent, ...data.candidates.map(name => row.candidates[name].verdict)])));
    output.push(details);
    results.replaceChildren(...output);
  }

  function showResult(prefix, entry) {
    return node("p", prefix + " [" + entry.input.join(", ") + "] · expected " +
      entry.expected + " · observed " + entry.actual);
  }

  function renderDiscovery(data) {
    const content = [
      node("h3", "Verified discovery"),
      node("p", data.accepted.length + " candidates verified · " + data.discarded.length + " discarded"),
      table(["Assignment", "Model"], data.models.map(role => [role.role, role.provider + " / " + role.model]))
    ];
    for (const candidate of data.accepted) {
      const card = node("section", undefined, "forge-finding");
      card.append(node("h4", candidate.misconception),
        node("p", candidate.samples_passed + " setter samples passed · " +
          candidate.small_inputs_checked + " small inputs checked"),
        showResult("Exhaustive witness", candidate.witness));
      if (candidate.tests.length) {
        for (const test of candidate.tests) {
          card.append(showResult("Verified AI test", test));
        }
      } else {
        card.append(node("p", "No proposed test exposed this candidate. The exhaustive witness is shown above."));
      }
      const code = node("details");
      code.append(node("summary", "Generated Python"), node("pre", candidate.source));
      card.append(code);
      content.push(card);
    }
    if (data.discarded.length) {
      content.push(table(["Discarded candidate", "Reason"], data.discarded.map(row => [row.category, row.reason])));
    }
    results.replaceChildren(...content);
  }

  function configureForm() {
    const selection = element("project").value;
    const isCache = selection === "discovery";
    fields.hidden = selection !== "custom";
    element("cache-note").hidden = !isCache;
    element("design-option").hidden = isCache;
    element("seed-option").hidden = isCache;
    element("stress-option").hidden = isCache;
    element("pool-note").hidden = isCache || element("models").value !== "relay";
    element("run").textContent = isCache ? "Show verified discovery" : "Run verification";
  }

  element("project").addEventListener("change", configureForm);
  element("models").addEventListener("change", configureForm);
  element("form").addEventListener("submit", async event => {
    event.preventDefault();
    if (element("run").disabled) return;
    report = null;
    status.textContent = "";
    status.classList.remove("error");
    element("empty").hidden = true;
    results.replaceChildren();
    exportButton.disabled = true;
    element("run").disabled = true;
    try {
      if (element("project").value === "discovery") {
        const cached = await fetch("/assets/discovery.json");
        if (!cached.ok) throw new Error("The verified discovery cache is unavailable.");
        report = await cached.json();
        renderDiscovery(report);
        exportButton.disabled = false;
        status.textContent = "Showing saved results from an offline judge run.";
        return;
      }
      const request = project();
      status.textContent = request.models === "off" ? "Verifying test cases locally…" : "Designing and verifying test cases…";
      const response = await fetch("/api/forge/run", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(request)
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Verification could not run.");
      report = data;
      render(report);
      exportButton.disabled = false;
      status.textContent = "Verification finished.";
    } catch (error) {
      status.textContent = error.message;
      status.classList.add("error");
    } finally {
      element("run").disabled = false;
    }
  });

  exportButton.addEventListener("click", () => {
    if (!report) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], {type: "application/json"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = report.format === "forge-discovery/1" ? "relay-forge-discovery.json" : "relay-forge-report.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
})();
