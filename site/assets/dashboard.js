async function loadDataset(name) {
  const inline = document.getElementById("inline-" + name);
  if (inline) return JSON.parse(inline.textContent);
  const response = await fetch("data/" + name + ".json", {cache: "no-store"});
  if (!response.ok) throw new Error(name + ".json · HTTP " + response.status);
  return response.json();
}

(async () => {
  const status = document.getElementById("dashboard-status");
  const body = document.getElementById("dashboard-body");
  try {
    const [market, eventData, noteData] = await Promise.all(["market", "events", "notes"].map(loadDataset));
    if ([market, eventData, noteData].some(dataset => dataset.schema !== 1) ||
        !market.observations?.length || !Array.isArray(eventData.events) ||
        !Array.isArray(noteData.notes) || noteData.as_of !== market.as_of) {
      throw new Error("공개 데이터 버전이 일치하지 않습니다.");
    }
    body.hidden = false;
    startDashboard(market, eventData, noteData);
    status.hidden = true;
  } catch (error) {
    body.hidden = true;
    status.dataset.error = "true";
    status.textContent = "시장 데이터를 불러오지 못했습니다. " + error.message;
  }
})();

function startDashboard(market, eventData, noteData) {
  const dayMs = 86400000;
  const dayNumber = date => Date.parse(date + "T00:00:00Z") / dayMs;
  const isoDay = day => new Date(day * dayMs).toISOString().slice(0, 10);
  const shortDay = date => date.slice(5).replace("-", "/");
  const shortNumber = new Intl.NumberFormat("ko-KR", {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const signed = value => (value > 0 ? "+" : value < 0 ? "−" : "") + Math.abs(value);
  const byId = id => document.getElementById(id);

  const seriesInfo = {
    sp: {label: "S&P 500", color: "#175a9a", dash: []},
    nasdaq: {label: "나스닥", color: "#7a42a2", dash: [8, 4]},
    kospi: {label: "코스피", color: "#06715e", dash: [3, 4]},
    kosdaq: {label: "코스닥", color: "#9b382e", dash: [10, 3, 2, 3]},
    yield10: {label: "미 10년물", color: "#805410", dash: []}
  };
  const seriesKeys = Object.keys(seriesInfo);
  const observations = market.observations.map(row => ({...row, day: dayNumber(row.date)}));
  const marketEvents = eventData.events.map(event => ({...event, day: dayNumber(event.date)}));
  const noteByDate = new Map(noteData.notes.map(note => [note.date, note]));

  const reportDate = byId("report-date");
  const reports = [...noteData.notes].reverse();
  reportDate.replaceChildren(...reports.map(note => {
    const option = makeNode("option", note.date + " · " + note.title);
    option.value = note.date;
    return option;
  }));
  const availableKeys = seriesKeys.filter(key => observations.some(row => Number.isFinite(row[key])));
  const publicChart = market.provider === "treasury";
  const seriesInputs = [...document.querySelectorAll("[data-chart-series]")];
  for (const input of seriesInputs) {
    const show = availableKeys.includes(input.dataset.chartSeries);
    input.checked = show;
    input.closest("label").hidden = !show;
  }
  byId("chart-layout-tools").hidden = availableKeys.filter(key => key !== "yield10").length < 2;
  if (publicChart) {
    byId("chart-title").textContent = "미 국채 10년물 · 최근 1년";
    byId("chart-guide").textContent = "미 재무부가 공개한 10년 만기 수익률입니다. 미국 관측일의 다음 서울 날짜에 표시합니다.";
  } else {
    byId("chart-source-description").textContent = "한국 거래일에 국내 종가와 서울 기준으로 확인할 수 있었던 직전 미국 종가를 놓았습니다.";
  }
  const presets = [...document.querySelectorAll("[data-window]")];
  const start = byId("chart-start");
  const end = byId("chart-end");
  const lastDate = market.as_of;
  const firstDate = market.from_date;
  for (const field of [start, end]) {
    field.min = firstDate;
    field.max = lastDate;
  }
  const marketHost = byId("market-chart");
  const axis = byId("chart-axis");
  const markers = byId("event-markers");
  const eventList = byId("event-list");
  let rows = [];
  let windowEvents = [];
  let windowStart = dayNumber(firstDate);
  let windowEnd = dayNumber(lastDate);
  let visibleDays = [];
  let selectedDate = reports[0]?.date ?? lastDate;
  let eventSelection = [];
  let bases = {};

  function makeNode(tag, content) {
    const node = document.createElement(tag);
    node.textContent = content;
    return node;
  }

  function xPosition(day, width) {
    const ratio = windowStart === windowEnd ? 0.5 : (day - windowStart) / (windowEnd - windowStart);
    return plotLeft + (width - plotLeft - plotRight) * ratio;
  }

  function shiftedMonths(iso, count) {
    const source = new Date(dayNumber(iso) * dayMs);
    const first = new Date(Date.UTC(source.getUTCFullYear(), source.getUTCMonth() - count, 1));
    const last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0));
    first.setUTCDate(Math.min(source.getUTCDate(), last.getUTCDate()));
    return first.toISOString().slice(0, 10);
  }

  function updateRange(preset = "", syncNavigator = true) {
    windowStart = dayNumber(start.value);
    windowEnd = dayNumber(end.value);
    rows = observations.filter(row => row.day >= windowStart && row.day <= windowEnd);
    windowEvents = marketEvents.filter(event => event.day >= windowStart && event.day <= windowEnd);
    visibleDays = [...new Set([...rows, ...windowEvents].map(item => item.day))].sort((a, b) => a - b);
    bases = Object.fromEntries(seriesKeys.map(key => [key, rows.find(row => row[key] != null)]));
    for (const button of presets) button.setAttribute("aria-pressed", String(button.dataset.window === preset));
    byId("chart-window").textContent = start.value + " ~ " + end.value + " KST · " + rows.length + "거래일 · 이벤트 " + windowEvents.length + "건";
    byId("event-count").textContent = "기간 내 주요 이벤트 " + windowEvents.length + "건";
    byId("chart-event-list").hidden = !windowEvents.length;
    eventList.replaceChildren(...windowEvents.map(event => eventButton([event])));
    const keepDate = selectedDate >= start.value && selectedDate <= end.value;
    selectDate(keepDate ? selectedDate : (rows.at(-1)?.date ?? windowEvents.at(-1)?.date ?? end.value));
    renderMarkers();
    if (byId("chart-source").open) renderSourceTable();
    if (syncNavigator) updateNavigatorWindow();
  }

  function setPreset(preset) {
    end.value = lastDate;
    const from = preset === "week" ? isoDay(dayNumber(lastDate) - 7) : shiftedMonths(lastDate, Number(preset));
    start.value = from < firstDate ? firstDate : from;
    updateRange(preset);
  }

  function selectDate(date, events = windowEvents.filter(event => event.date === date)) {
    selectedDate = date;
    eventSelection = events;

    if (noteByDate.has(date)) reportDate.value = date;
    else reportDate.selectedIndex = -1;
    renderDayNote(date);
    const detail = byId("event-detail");
    detail.hidden = events.length === 0;
    detail.replaceChildren(...events.map(event => {
      const article = makeNode("article", "");
      const title = makeNode("strong", event.date + " · " + event.title);
      const link = makeNode("a", event.source);
      link.href = event.url;
      const text = makeNode("p", event.description + " ");
      text.append(link);
      article.append(title, text);
      return article;
    }));
    updatePressedEvents();
    renderSelection();
    renderMain();
  }

  function renderSourceTable() {
    const showUs = availableKeys.includes("sp") || availableKeys.includes("nasdaq");
    const showRate = availableKeys.includes("yield10");
    const header = document.createElement("tr");
    const columns = ["서울 날짜", ...(showUs ? ["미 주식 거래일"] : []),
      ...(showRate ? ["미 국채 관측일"] : []), ...availableKeys.map(key => seriesInfo[key].label)];
    for (const label of columns) {
      const cell = makeNode("th", label);
      cell.scope = "col";
      header.append(cell);
    }
    byId("chart-source-heading").replaceChildren(header);
    byId("chart-source-rows").replaceChildren(...[...rows].reverse().map(row => {
      const tr = document.createElement("tr");
      const entries = [row.date, ...(showUs ? [row.us] : []), ...(showRate ? [row.treasury] : []), ...availableKeys.map(key => row[key] == null
        ? "—" : shortNumber.format(row[key]) + (key === "yield10" ? "%" : ""))];
      entries.forEach((value, index) => {
        const cell = makeNode(index === 0 ? "th" : "td", value ?? "—");
        if (index === 0) cell.scope = "row";
        tr.append(cell);
      });
      return tr;
    }));
  }

  function eventButton(group, onAxis = false) {
    const lone = group.length === 1;
    const caption = lone ? shortDay(group[0].date) + " " + group[0].title
      : shortDay(group[0].date) + " 외 " + (group.length - 1) + "건";
    const button = makeNode("button", caption);
    button.type = "button";
    button.className = onAxis ? "event-marker" : "date";
    button.dataset.eventDates = group.map(event => event.date).join(",");
    button.setAttribute("aria-controls", "event-detail");
    button.setAttribute("aria-label", group.map(event => event.date + " " + event.title).join(", "));
    button.addEventListener("click", () => selectDate(group[0].date, group));
    return button;
  }

  function updatePressedEvents() {
    const selected = new Set(eventSelection.map(event => event.date));
    for (const button of document.querySelectorAll("[data-event-dates]")) {
      button.setAttribute("aria-pressed", String(button.dataset.eventDates.split(",").some(date => selected.has(date))));
    }
  }

  function renderMarkers() {
    axis.hidden = windowEvents.length === 0;
    if (axis.hidden) {
      markers.replaceChildren();
      return;
    }
    const width = axis.clientWidth;
    const groups = [];
    for (const event of windowEvents) {
      const x = xPosition(event.day, width);
      const last = groups.at(-1);
      if (last && x - last.x < 48) last.events.push(event);
      else groups.push({x, events: [event]});
    }
    const activeLabel = markers.contains(document.activeElement) ? document.activeElement.dataset.eventDates : null;
    const ticks = windowEvents.map(event => {
      const dot = makeNode("span", "");
      dot.className = "event-tick";
      dot.setAttribute("aria-hidden", "true");
      dot.style.left = xPosition(event.day, width) + "px";
      return dot;
    });
    const buttons = groups.map(group => eventButton(group.events, true));
    markers.replaceChildren(...ticks, ...buttons);
    const laneRight = [3, 3, 3];
    buttons.forEach((button, i) => {
      const group = groups[i];
      const buttonWidth = button.offsetWidth;
      const left = Math.max(4, Math.min(group.x - buttonWidth / 2, width - buttonWidth - 4));
      const lane = laneRight.findIndex(right => left > right);
      if (lane < 0) {
        button.hidden = true;
        return;
      }
      laneRight[lane] = left + buttonWidth + 5;
      button.style.left = left + "px";
      button.style.top = (3 + lane * 24) + "px";
    });
    updatePressedEvents();
    if (activeLabel) buttons.find(button => !button.hidden && button.dataset.eventDates === activeLabel)?.focus();
  }


  let mode = "separate";
  let chart;
  let navigator;
  let navigatorRangeFrame = 0;
  let plotWidth = 0;
  let plotLeft = 70;
  let plotRight = 22;

  function activeSeries() {
    return seriesInputs.filter(input => input.checked).map(input => input.dataset.chartSeries);
  }

  function makePanels(keys) {
    if (mode === "separate") return keys.map(key => ({keys: [key], label: seriesInfo[key].label}));
    const prices = keys.filter(key => key !== "yield10");
    const panels = prices.length ? [{keys: prices, label: prices.length > 1 ? "주가지수" : seriesInfo[prices[0]].label}] : [];
    if (keys.includes("yield10")) panels.push({keys: ["yield10"], label: seriesInfo.yield10.label});
    return panels;
  }

  function setPlotDimensions(panels) {
    plotWidth = byId("range-navigator").clientWidth;
    const narrow = plotWidth < 490;
    const axes = Math.max(1, ...panels.map(panel => panel.keys.length));
    const axisSpacing = narrow ? 41 : 58;
    plotLeft = (narrow ? 51 : 71) + (axes >= 3 ? axisSpacing : 0);
    plotRight = (axes >= 2 ? (narrow ? 51 : 71) : 22) + (axes === 4 ? axisSpacing : 0);
    axis.style.setProperty("--chart-left", plotLeft + "px");
    axis.style.setProperty("--chart-right", plotRight + "px");
    return {narrow, axisSpacing};
  }

  const axisNumber = new Intl.NumberFormat("ko-KR", {maximumFractionDigits: 2});
  const formatActual = (key, value) => value == null
    ? "—" : shortNumber.format(value) + (key === "yield10" ? "%" : "");

  function axisRange(key) {
    const values = rows.map(row => row[key]).filter(value => value != null);
    if (!values.length) return {};
    const low = Math.min(...values);
    const high = Math.max(...values);
    const pad = Math.max((high - low) * 0.06, key === "yield10" ? 0.02 : high * 0.001);
    const rawInterval = (high - low + 2 * pad) / 4;
    const magnitude = 10 ** Math.floor(Math.log10(rawInterval));
    const factor = [1, 1.5, 2, 2.5, 3, 4, 5, 7.5, 10].find(value => value * magnitude >= rawInterval);
    const interval = Number((factor * magnitude).toPrecision(8));
    return {
      min: Number((Math.floor((low - pad) / interval) * interval).toPrecision(10)),
      max: Number((Math.ceil((high + pad) / interval) * interval).toPrecision(10)),
      interval
    };
  }

  function dateForValue(value) {
    return isoDay(Math.round(value / dayMs));
  }

  function tooltipText(items, active) {
    if (!items.length) return "";
    const date = dateForValue(items[0].value[0]);
    const row = rows.find(item => item.date === date);
    if (!row) return date;
    const dateLabels = [date + " KST"];
    if (active.some(key => key === "sp" || key === "nasdaq") && row.us) dateLabels.push("미 주식 " + shortDay(row.us));
    if (active.includes("yield10") && row.treasury) dateLabels.push("미 국채 " + shortDay(row.treasury));
    return [dateLabels.join(" · "), ...active.map(key => seriesInfo[key].label + "  " + formatActual(key, row[key]))].join("\n");
  }

  function renderMain() {
    const active = activeSeries();
    const panels = makePanels(active);
    const {narrow, axisSpacing} = setPlotDimensions(panels);
    marketHost.hidden = !rows.length || !panels.length;
    byId("market-surface").hidden = marketHost.hidden;
    byId("plot-empty").hidden = Boolean(rows.length) || !panels.length;
    byId("chart-empty").hidden = Boolean(panels.length);
    byId("overlay-guide").hidden = mode !== "overlay" || !panels.some(panel => panel.keys.length > 1);
    if (marketHost.hidden) return;

    const rowHeight = narrow ? 113 : 125;
    const heightOf = panel => panel.keys.length > 1 ? (narrow ? 245 : 280) : rowHeight;
    const timeMin = windowStart * dayMs;
    const timeMax = windowEnd * dayMs;
    const xAxis = [];
    const yAxis = [];
    const grid = [];
    const title = [];
    const series = [];
    const selectedDay = dayNumber(selectedDate);
    const lines = windowEvents.map(event => ({
      xAxis: event.day * dayMs,
      lineStyle: {color: "#83a89c", width: 1, type: "dashed", opacity: 0.82}
    }));
    if (selectedDay >= windowStart && selectedDay <= windowEnd) {
      lines.push({xAxis: selectedDay * dayMs, lineStyle: {color: "#3b675e", width: 1, type: "solid"}});
    }
    let top = 0;
    panels.forEach((panel, panelIndex) => {
      const rowHeight = heightOf(panel);
      const last = panelIndex === panels.length - 1;
      const overlay = panel.keys.length > 1;
      title.push({
        text: panel.label, left: plotLeft, top: top + 7, padding: 0,
        textStyle: {fontSize: 13, fontWeight: 650, color: overlay ? "#263836" : seriesInfo[panel.keys[0]].color}
      });
      grid.push({
        left: plotLeft, right: plotRight, top: top + 31, height: rowHeight - 43,
        outerBoundsMode: "none", containLabel: false
      });
      xAxis.push({
        gridIndex: panelIndex, type: "time", min: timeMin === timeMax ? timeMin - dayMs / 2 : timeMin,
        max: timeMin === timeMax ? timeMax + dayMs / 2 : timeMax,
        minInterval: dayMs, splitNumber: Math.max(2, Math.floor((marketHost.clientWidth - plotLeft - plotRight) / 80)),
        axisLine: {show: true, lineStyle: {color: "#b9ceca"}},
        axisLabel: {
          show: last, showMinLabel: true, showMaxLabel: true, hideOverlap: true,
          color: "#536663", fontSize: 11, margin: 10,
          formatter: value => shortDay(dateForValue(value))
        },
        axisTick: {show: last, lineStyle: {color: "#b9ceca"}},
        splitLine: {show: true, lineStyle: {color: "#e8efed"}},
        axisPointer: {show: true, snap: true, label: {show: false}}
      });
      panel.keys.forEach((key, keyIndex) => {
        const meta = seriesInfo[key];
        const axisIndex = yAxis.length;
        yAxis.push({
          ...axisRange(key), gridIndex: panelIndex, type: "value", scale: true,
          position: keyIndex % 2 ? "right" : "left",
          offset: Math.floor(keyIndex / 2) * axisSpacing,
          axisLine: {show: overlay, lineStyle: {color: meta.color, opacity: 0.65}},
          axisTick: {show: false},
          axisLabel: {
            color: overlay ? meta.color : "#536663", fontSize: narrow ? 10 : 11,
            margin: narrow ? 4 : 7,
            formatter: value => axisNumber.format(value) + (key === "yield10" ? "%" : ""),
            hideOverlap: true
          },
          splitLine: {show: keyIndex === 0, lineStyle: {color: "#e3ebe9"}}
        });
        series.push({
          name: meta.label, type: "line", xAxisIndex: panelIndex, yAxisIndex: axisIndex,
          data: rows.map(row => [row.day * dayMs, row[key]]),
          showSymbol: rows.length <= 12, symbol: "circle", symbolSize: 5, animation: false,
          itemStyle: {color: meta.color},
          lineStyle: {color: meta.color, width: 2, type: overlay && meta.dash.length ? meta.dash : "solid"},
          emphasis: {disabled: true},
          markLine: keyIndex === 0 ? {symbol: "none", silent: true, label: {show: false}, data: lines} : undefined
        });
      });
      top += rowHeight;
    });

    marketHost.style.height = top + 21 + "px";
    if (!chart) {
      chart = echarts.init(marketHost);
      chart.getZr().on("click", selectChartPoint);
    } else {
      chart.resize({silent: true});
    }
    chart.setOption({
      animation: false, useUTC: true,
      textStyle: {fontFamily: 'system-ui, "Malgun Gothic", sans-serif'},
      title, grid, xAxis, yAxis, series,
      axisPointer: {link: [{xAxisIndex: "all"}], lineStyle: {color: "#477870", type: "dashed"}},
      tooltip: {
        trigger: "axis", axisPointer: {type: "line"}, triggerOn: "mousemove|click",
        renderMode: "richText", confine: true, appendToBody: false,
        backgroundColor: "#fff", borderColor: "#bbccc8", textStyle: {color: "#1c292a", fontSize: 12, lineHeight: 19},
        formatter: items => tooltipText(items, active)
      }
    }, {notMerge: true, silent: true});
  }

  function renderSelection() {
    const active = activeSeries();
    const current = rows.find(row => row.date === selectedDate);
    const selection = byId("chart-selection");
    if (!current || !active.length) {
      selection.textContent = selectedDate + " KST" + (!current ? " · 이 날짜의 거래일 관측값이 없습니다." : "");
      return;
    }
    const stamp = [current.date + " KST"];
    if (current.us && active.some(key => key === "sp" || key === "nasdaq")) stamp.push("미국 주식 " + current.us);
    if (current.treasury && active.includes("yield10")) stamp.push("미 국채 " + current.treasury);
    const heading = makeNode("strong", stamp.join(" · "));
    const values = active.map(key => {
      const raw = formatActual(key, current[key]);
      if (current[key] == null || !bases[key]) return seriesInfo[key].label + " " + raw;
      const base = bases[key][key];
      const change = key === "yield10" ? signed(Math.round((current[key] - base) * 100)) + "bp"
        : signed(Number(((current[key] / base - 1) * 100).toFixed(2))) + "%";
      return seriesInfo[key].label + " " + raw + " (" + change + ")";
    });
    const origin = [...new Set(active.flatMap(key => bases[key] ? [bases[key].date] : []))];
    selection.replaceChildren(heading, document.createElement("br"), document.createTextNode(values.join(" / ")));
    if (origin.length) selection.append(makeNode("small", " · 괄호는 첫 관측일(" + origin.join(", ") + ") 대비 변화"));
    if (noteByDate.has(selectedDate)) {
      const link = makeNode("a", "일별 해설");
      link.href = "#day-note";
      selection.append(link);
    }
  }

  const firstDay = dayNumber(firstDate);
  const lastDay = dayNumber(lastDate);
  const toPercent = day => lastDay === firstDay ? 0 : (day - firstDay) / (lastDay - firstDay) * 100;

  function updateNavigatorWindow() {
    navigator?.dispatchAction({
      type: "dataZoom", dataZoomId: "year-brush",
      start: toPercent(windowStart), end: toPercent(windowEnd)
    }, {silent: true});
  }

  function renderNavigator() {
    const active = activeSeries();
    const key = active[0] ?? availableKeys[0] ?? "yield10";
    byId("navigator-caption").textContent = "1년 범위 조절 · 손잡이를 드래그하세요 · 배경 " + seriesInfo[key].label;
    if (!navigator) {
      navigator = echarts.init(byId("range-navigator"));
      navigator.on("datazoom", handleNavigatorRange);
    } else {
      navigator.resize({silent: true});
    }
    navigator.setOption({
      animation: false, useUTC: true,
      grid: {left: plotLeft, right: plotRight, top: 3, bottom: 34, outerBoundsMode: "none"},
      xAxis: {type: "time", show: false, min: firstDay * dayMs, max: lastDay * dayMs},
      yAxis: {type: "value", show: false, scale: true},
      series: [{
        type: "line", data: observations.map(row => [row.day * dayMs, row[key]]),
        silent: true, showSymbol: false, lineStyle: {width: 1.2, color: "#739d94"},
        areaStyle: {color: "#c7ddd6"}
      }],
      dataZoom: [{
        id: "year-brush", type: "slider", xAxisIndex: 0, filterMode: "none",
        start: toPercent(windowStart), end: toPercent(windowEnd), minSpan: 0,
        left: plotLeft, right: plotRight, bottom: 4, height: 25, throttle: 65,
        brushSelect: true, showDetail: false, showDataShadow: false,
        borderColor: "#abc4be", backgroundColor: "#eef4f2", fillerColor: "rgba(34,133,114,.20)",
        handleStyle: {color: "#fff", borderColor: "#4b8175"},
        moveHandleStyle: {color: "#6f9b91"}, emphasis: {handleStyle: {color: "#def0ea"}}
      }]
    }, {notMerge: true, silent: true});
  }

  function handleNavigatorRange(event) {
    const value = event.batch?.[0] ?? event;
    if (!Number.isFinite(value.start) || !Number.isFinite(value.end)) return;
    const from = Math.max(firstDay, Math.round(firstDay + value.start / 100 * (lastDay - firstDay)));
    const to = Math.min(lastDay, Math.round(firstDay + value.end / 100 * (lastDay - firstDay)));
    if (navigatorRangeFrame) cancelAnimationFrame(navigatorRangeFrame);
    if (from === windowStart && to === windowEnd) return;
    navigatorRangeFrame = requestAnimationFrame(() => {
      navigatorRangeFrame = 0;
      start.value = isoDay(from);
      end.value = isoDay(to);
      updateRange("", false);
    });
  }

  function selectChartPoint(event) {
    if (!visibleDays.length) return;
    const index = chart.getOption().grid.findIndex((_, gridIndex) =>
      chart.containPixel({gridIndex}, [event.offsetX, event.offsetY]));
    if (index < 0) return;
    const x = chart.convertFromPixel({xAxisIndex: index}, event.offsetX) / dayMs;
    const day = visibleDays.reduce((best, next) => Math.abs(next - x) < Math.abs(best - x) ? next : best);
    selectDate(isoDay(day));
  }

  function updateLayout() {
    renderMain();
    renderSelection();
    renderMarkers();
    renderNavigator();
  }


  for (const button of presets) button.addEventListener("click", () => setPreset(button.dataset.window));
  for (const field of [start, end]) field.addEventListener("change", () => {
    if (!start.validity.valid || !end.validity.valid) {
      byId("chart-window").textContent = firstDate + "부터 " + lastDate + "까지 날짜를 입력하세요.";
      return;
    }
    if (start.value > end.value) {
      if (field === start) end.value = start.value;
      else start.value = end.value;
    }
    updateRange();
  });

  reportDate.addEventListener("change", () => selectDate(reportDate.value));
  const layoutButtons = [...document.querySelectorAll("[data-layout]")];
  for (const button of layoutButtons) {
    button.addEventListener("click", () => {
      mode = button.dataset.layout;
      for (const option of layoutButtons) option.setAttribute("aria-pressed", String(option === button));
      updateLayout();
    });
  }
  for (const input of seriesInputs) input.addEventListener("change", updateLayout);
  byId("chart-source").addEventListener("toggle", event => {
    if (event.currentTarget.open) renderSourceTable();
  });
  marketHost.addEventListener("keydown", event => {
    const key = event.key;
    if (!visibleDays.length || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(key)) return;
    event.preventDefault();
    const current = dayNumber(selectedDate);
    const day = key === "Home" ? visibleDays[0] : key === "End" ? visibleDays.at(-1)
      : key === "ArrowLeft" ? visibleDays.findLast(item => item < current) ?? visibleDays[0]
      : visibleDays.find(item => item > current) ?? visibleDays.at(-1);
    selectDate(isoDay(day));
  });

  function appendSources(container, sources) {
    container.replaceChildren();
    for (const item of sources) {
      const url = new URL(item.url);
      if (url.protocol !== "https:") continue;
      const link = makeNode("a", item.label);
      link.href = url.href;
      if (container.childNodes.length) container.append(document.createTextNode(" · "));
      container.append(link);
    }
  }

  function renderDayNote(date) {
    const element = byId("day-note");
    const note = noteByDate.get(date);
    if (!note) {
      element.replaceChildren(makeNode("p", date + " · 등록된 거래일 해설이 없습니다."));
      return;
    }
    const label = note.kind === "researched" ? "미국 " + note.us_session + " · 한국 " + note.kr_session
      : "편집 해설";
    const heading = makeNode("h3", date + " · " + note.title);
    const list = makeNode("ul", "");
    for (const [role, content] of [["사실", note.fact], ["해석", note.interpretation], ["다음 확인", note.follow_up]]) {
      const item = makeNode("li", "");
      const badge = makeNode("span", role);
      badge.dataset.role = "";
      item.append(badge, document.createTextNode(content));
      list.append(item);
    }
    const sources = makeNode("p", "");
    appendSources(sources, note.sources);
    const meta = makeNode("p", label);
    meta.className = "note-meta";
    element.replaceChildren(heading, meta, list, sources);
  }

  function renderSummary() {
    const latest = observations.at(-1);
    const month = shiftedMonths(latest.date, 1);
    const previous = [observations.at(-2), observations.at(-6), observations.findLast(row => row.date <= month)];
    const elements = availableKeys.map(key => {
      const tr = document.createElement("tr");
      const header = makeNode("th", seriesInfo[key].label);
      header.scope = "row";
      tr.append(header, makeNode("td", formatActual(key, latest[key])));
      for (const row of previous) {
        const base = row?.[key];
        const change = !base || latest[key] == null ? null : key === "yield10"
          ? Math.round((latest[key] - base) * 100)
          : Number(((latest[key] / base - 1) * 100).toFixed(2));
        const td = makeNode("td", change == null ? "—" : signed(change) + (key === "yield10" ? "bp" : "%"));
        if (change > 0) td.className = "up";
        if (change < 0) td.className = "down";
        tr.append(td);
      }
      return tr;
    });
    byId("summary-rows").replaceChildren(...elements);
    byId("dashboard-date").textContent = "Trend Decoder · " + (reports[0]?.date ?? latest.date) + " KST" + (publicChart ? "" : " · 로컬용");
    byId("dashboard-headline").textContent = reports[0]?.title ?? "한국과 미국 주요 지수 · 미 국채 금리";
    appendSources(byId("market-sources"), market.sources);
  }

  renderSummary();

  setPreset("12");
  const requestedReport = new URLSearchParams(location.search).get("date");
  if (noteByDate.has(requestedReport)) selectDate(requestedReport);
  renderNavigator();
  if (typeof ResizeObserver === "function") {
    const resize = new ResizeObserver(() => {
      if (plotWidth !== byId("range-navigator").clientWidth) updateLayout();
    });
    resize.observe(byId("chart-title").parentElement);
  }
}
