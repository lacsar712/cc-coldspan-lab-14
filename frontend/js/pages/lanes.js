/* 冷链跨段 · 廊道名册（含 cs_f14 廊道占用边亮灯面板） */
(function () {
  CS.bindPage({
    active: 'lanes',
    apiBase: '/api/lanes',
    preferredKeys: ['id', 'lane_code', 'zone_name', 'temp_set_c', 'status', 'note'],
    formMap: {
      temp_set_c: (v) => Number(v),
    },
  });

  function lightBadge(item) {
    if (item.dual_attempt) {
      return '<span class="badge st-dual">双廊拒占戳</span>';
    }
    if (item.occupied) {
      return '<span class="badge lane-light-ok">占用亮灯</span>';
    }
    return '<span class="badge lane-light-idle">空闲</span>';
  }

  function renderLights(items) {
    var host = document.getElementById('lane-lights');
    if (!host) return;
    if (!items || !items.length) {
      host.innerHTML = '<p class="empty">廊道名册为空。</p>';
      return;
    }
    var html = '<table><thead><tr>' +
      '<th>廊道编码</th><th>温区名称</th><th>名册状态</th><th>占用亮灯</th>' +
      '<th>正式占用箱</th><th>双廊争用/拒因</th><th>详情</th></tr></thead><tbody>';
    items.forEach(function (it) {
      var boxes = (it.official_boxes || []).map(CS.esc).join('、') || '—';
      var dual = '—';
      if (it.dual_attempt) {
        var reasons = (it.refused_rows || []).map(function (r) {
          return '<div class="occ-cell-reason">' + CS.esc(r.box_code) + '：' +
            CS.esc(r.refuse_reason || '同箱双廊拒绝') + '</div>';
        }).join('');
        dual = '<span class="badge st-dual">双廊戳</span>' + reasons;
      }
      html += '<tr>' +
        '<td>' + CS.esc(it.lane_code) + '</td>' +
        '<td>' + CS.esc(it.zone_name || '') + '</td>' +
        '<td>' + CS.statusBadge(it.lane_status || it.status || '') + '</td>' +
        '<td>' + lightBadge(it) + '</td>' +
        '<td>' + boxes + '</td>' +
        '<td>' + dual + '</td>' +
        '<td class="row-actions"><button type="button" class="btn-sm lane-detail-btn" data-lane="' +
          CS.esc(it.lane_code) + '">廊道详情</button></td>' +
        '</tr>';
    });
    html += '</tbody></table>';
    host.innerHTML = html;
    host.querySelectorAll('.lane-detail-btn').forEach(function (btn) {
      btn.addEventListener('click', function () { loadLaneDetail(btn.getAttribute('data-lane')); });
    });
  }

  async function loadLights() {
    try {
      var data = await CS.api('GET', '/api/lane-lights');
      renderLights(data.items || []);
    } catch (e) {
      var host = document.getElementById('lane-lights');
      if (host) host.innerHTML = '<p class="empty">亮灯读取失败：' + CS.esc(String(e.message || e)) + '</p>';
    }
  }

  async function loadLaneDetail(laneCode) {
    var out = document.getElementById('lane-edge-detail');
    if (out) out.textContent = '正在打开廊道 ' + laneCode + ' 详情…';
    try {
      var d = await CS.api('GET', '/api/lane-edges/' + encodeURIComponent(laneCode));
      var lane = d.lane || {};
      var lines = [];
      lines.push('廊道详情：' + (lane.lane_code || laneCode) + '（' + (lane.zone_name || '') + '）');
      lines.push('名册状态：' + (lane.status || '未知') + '　设定温度：' + (lane.temp_set_c ?? '-') +
        '℃　备注：' + (lane.note || ''));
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

  document.getElementById('btn-lane-light-refresh')?.addEventListener('click', loadLights);
  // 名册状态/廊道写入后刷新亮灯
  document.getElementById('action-form')?.addEventListener('submit', function () {
    setTimeout(loadLights, 350);
    setTimeout(loadLights, 1200);
  });
  document.getElementById('btn-refresh')?.addEventListener('click', function () {
    setTimeout(loadLights, 200);
  });

  CS.ready(function () { loadLights(); });
})();
