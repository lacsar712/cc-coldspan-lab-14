/* 冷链跨段 · 到件收货（含 cs_f14 同箱双廊占用册面板） */
(function () {
  CS.bindPage({
    active: 'intake',
    apiBase: '/api/intake',
    preferredKeys: ['id', 'lot_no', 'box_code', 'lane_code', 'product_sku', 'qty', 'status'],
    formMap: {
      qty: (v) => Number(v),
    },
  });

  var occRows = [];

  function badge(text, cls) {
    return '<span class="badge ' + (cls || 'st-neutral') + '">' + CS.esc(text) + '</span>';
  }

  function stateBadge(row) {
    if (row.track === '正式集合' && row.state === '占上') return badge('正式占上', 'st-ok');
    if (row.state === '拒占') return badge('拒占·双廊戳', 'st-dual');
    return badge(row.state || row.result || '-', 'st-warn');
  }

  function renderOccTable() {
    var host = document.getElementById('occ-table');
    if (!host) return;
    var kw = (document.getElementById('occ-box-filter')?.value || '').trim();
    var rows = occRows.filter(function (r) {
      return !kw || String(r.box_code || '').indexOf(kw) >= 0 ||
        String(r.lane_code || '').indexOf(kw) >= 0;
    });
    if (!rows.length) {
      host.innerHTML = '<p class="empty">暂无占用边：在上方业务写入给箱子占第一条廊道后，此处显示正式占用与双廊影子。</p>';
      return;
    }
    var html = '<table><thead><tr>' +
      '<th>箱号</th><th>廊道</th><th>名册状态</th><th>轨道</th><th>占用结果/戳记</th>' +
      '<th>拒因</th><th>详情</th></tr></thead><tbody>';
    rows.forEach(function (r) {
      var reason = r.refuse_reason ? '<div class="occ-cell-reason">' + CS.esc(r.refuse_reason) + '</div>' : '—';
      html += '<tr>' +
        '<td>' + CS.esc(r.box_code) + '</td>' +
        '<td>' + CS.esc(r.lane_code) + '<br><small>' + CS.esc(r.lane_name || '') + '</small></td>' +
        '<td>' + (r.lane_status ? CS.statusBadge(r.lane_status) : '—') + '</td>' +
        '<td>' + CS.esc(r.track) + '</td>' +
        '<td>' + stateBadge(r) + '</td>' +
        '<td>' + reason + '</td>' +
        '<td class="row-actions"><button type="button" class="btn-sm occ-detail-btn" data-lane="' +
          CS.esc(r.lane_code) + '">廊道详情</button></td>' +
        '</tr>';
    });
    html += '</tbody></table>';
    host.innerHTML = html;
    host.querySelectorAll('.occ-detail-btn').forEach(function (btn) {
      btn.addEventListener('click', function () { loadLaneDetail(btn.getAttribute('data-lane')); });
    });
  }

  async function loadOcc() {
    try {
      var data = await CS.api('GET', '/api/occupations');
      occRows = data.items || [];
      renderOccTable();
    } catch (e) {
      var host = document.getElementById('occ-table');
      if (host) host.innerHTML = '<p class="empty">占用册读取失败：' + CS.esc(String(e.message || e)) + '</p>';
    }
  }

  async function loadLaneDetail(laneCode) {
    var out = document.getElementById('occ-detail');
    if (out) out.textContent = '正在打开廊道 ' + laneCode + ' 详情…';
    try {
      var d = await CS.api('GET', '/api/lane-edges/' + encodeURIComponent(laneCode));
      var lane = d.lane || {};
      var lines = [];
      lines.push('廊道详情：' + (lane.lane_code || laneCode) + '（' + (lane.zone_name || '') + '）');
      lines.push('名册状态：' + (lane.status || '未知') + '　设定温度：' + (lane.temp_set_c ?? '-') + '℃　备注：' + (lane.note || ''));
      lines.push('占用边 ' + (d.edges || []).length + ' 行：');
      (d.edges || []).forEach(function (e, i) {
        lines.push('  [' + (i + 1) + '] ' + e.track + ' | ' + e.box_code + ' → ' + e.lane_code +
          ' | ' + e.state + ' | ' + e.stamp + (e.fingerprint ? ' | 指纹 ' + e.fingerprint : ''));
        if (e.refuse_reason) lines.push('      拒因：' + e.refuse_reason);
      });
      if (out) out.textContent = lines.join('\n');
    } catch (e) {
      if (out) out.textContent = '廊道详情读取失败：' + String(e.message || e);
    }
  }

  document.getElementById('btn-occ-refresh')?.addEventListener('click', loadOcc);
  document.getElementById('occ-box-filter')?.addEventListener('input', renderOccTable);
  // 收货表单提交后（无论成功占第一廊还是被拒第二廊）刷新占用册：
  // 被拒时影子行已落账，必须能立刻在列表读到拒因。
  document.getElementById('action-form')?.addEventListener('submit', function () {
    setTimeout(loadOcc, 350);
    setTimeout(loadOcc, 1200);
  });

  CS.ready(function () { loadOcc(); });
})();
