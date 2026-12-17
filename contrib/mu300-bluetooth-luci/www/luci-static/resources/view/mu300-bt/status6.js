'use strict';
'require view';
'require rpc';
'require ui';
'require mu300.common as M';

var getStatus = rpc.declare({ object: 'mu300-bt', method: 'status' });
var pairWindow = rpc.declare({ object: 'mu300-bt', method: 'pair_window', params: ['seconds'] });
var deviceAction = rpc.declare({ object: 'mu300-bt', method: 'device_action', params: ['mac', 'action'] });
var batteryGatt = rpc.declare({ object: 'mu300-bt', method: 'battery_gatt', params: ['action'] });
var autoConnect = rpc.declare({ object: 'mu300-bt', method: 'auto_connect', params: ['action'] });
var deviceIcon = rpc.declare({ object: 'mu300-bt', method: 'device_icon', params: ['icon'] });
var hfpAction = rpc.declare({ object: 'mu300-bt', method: 'hfp', params: ['action'] });
var panAction = rpc.declare({ object: 'mu300-bt', method: 'pan', params: ['action'] });

var CSS = `
.mbth-hero{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.mbth-icon{width:66px;height:66px;border-radius:20px;display:flex;align-items:center;justify-content:center;color:#fff;background:linear-gradient(135deg,var(--brand,var(--primary,#2f7bf6)),#7c3aed);box-shadow:0 8px 22px color-mix(in oklab,var(--brand,var(--primary,#2f7bf6)) 30%,transparent)}
.mbth-icon svg{width:36px;height:36px}
.mbth-name{font-size:34px;font-weight:750;line-height:1.05;letter-spacing:.01em}
.mbth-state{display:flex;align-items:center;gap:6px;font-size:.8rem;color:var(--text-muted,var(--text-light,#777));margin-top:5px}
.mbth-dot{width:8px;height:8px;border-radius:50%;background:var(--text-subtle,#aaa);flex:0 0 auto}
.mbth-dot.on{background:var(--success,#2FBF71);box-shadow:0 0 0 3px color-mix(in oklab,var(--success,#2FBF71) 18%,transparent)}
.mbth-battery{display:flex;align-items:center;gap:9px;margin-left:auto;color:var(--text,#222)}
.mbth-battery-icon{display:flex;align-items:center;gap:3px}
.mbth-shell{width:58px;height:28px;border:2.5px solid currentColor;border-radius:8px;padding:3px;display:flex}
.mbth-fill{display:block;height:100%;border-radius:4px;width:0%;transition:width .3s}
.mbth-nub{width:5px;height:12px;border-radius:0 3px 3px 0;background:currentColor}
.mbth-batt-cap{font-size:28px;font-weight:750;line-height:1;font-variant-numeric:tabular-nums}
.mbth-batt-label{display:block;font-size:.64rem;color:var(--text-muted,var(--text-light,#777));margin-top:3px}
.mud-kpis.mbth-kpis{grid-template-columns:repeat(4,minmax(0,1fr))}
@media(max-width:700px){.mud-kpis.mbth-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
.mbth-net-head{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap}
.mbth-net-title{font-size:1.05rem;font-weight:650}
.mbth-net-sub{display:block;font-size:.72rem;color:var(--text-muted,var(--text-light,#777));margin-top:2px}
.mbth-legend{display:flex;align-items:center;gap:12px;font-size:.72rem;color:var(--text-muted,var(--text-light,#777))}
.mbth-legend-dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px}
.mbth-legend-dot.down{background:var(--brand,var(--primary,#2f7bf6))}
.mbth-legend-dot.up{background:var(--success,#2FBF71)}
.mbth-net-rates{display:grid;grid-template-columns:minmax(120px,1fr) minmax(120px,1fr) auto;gap:12px;align-items:center;margin-top:11px}
.mbth-rate{display:flex;align-items:center;gap:9px;min-width:0}
.mbth-arrow{font-size:1.6rem;font-weight:600;line-height:1;flex:0 0 auto}
.mbth-arrow.down{color:var(--brand,var(--primary,#2f7bf6))}
.mbth-arrow.up{color:var(--success,#2FBF71)}
.mbth-rate-value{display:block;font-size:1.4rem;font-weight:750;line-height:1.1;font-variant-numeric:tabular-nums;white-space:nowrap}
.mbth-rate-label{display:block;font-size:.68rem;color:var(--text-muted,var(--text-light,#777));margin-top:2px}
.mbth-net-stats{display:grid;grid-template-columns:auto auto;gap:2px 10px;align-items:center;font-size:.72rem;color:var(--text-muted,var(--text-light,#777));justify-content:end}
.mbth-net-stats b{text-align:right;color:var(--text,#222);font-weight:600;font-variant-numeric:tabular-nums;white-space:nowrap}
.mbth-chart{height:154px;margin-top:6px}
.mbth-chart-empty{padding-top:58px;text-align:center;color:var(--text-muted,var(--text-light,#777));font-size:.78rem}
.mbth-switches{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
@media(max-width:700px){.mbth-switches{grid-template-columns:1fr}}
.mbth-toggle{display:flex;align-items:center;gap:12px;padding:10px 12px;border-radius:10px;background:var(--surface-sunken,rgba(127,127,127,.06));border:1px solid color-mix(in oklab,var(--hairline,var(--border,#ddd)) 65%,transparent);cursor:pointer}
.mbth-toggle-text{min-width:0;flex:1 1 auto}
.mbth-toggle-text b{display:block;font-size:.86rem;font-weight:650;line-height:1.25}
.mbth-toggle-text span{display:block;font-size:.69rem;color:var(--text-muted,var(--text-light,#777));line-height:1.35;margin-top:2px}
.mbth-switch{flex:0 0 auto;position:relative;display:inline-flex;align-items:center;justify-content:flex-start;width:46px;height:26px;box-sizing:border-box;border:none;border-radius:999px;padding:3px;line-height:0;-webkit-appearance:none;appearance:none;background:color-mix(in oklab,var(--text-muted,var(--text-light,#777)) 28%,transparent);cursor:pointer;transition:background .18s;outline:none}
.mbth-switch.on{background:var(--brand,var(--primary,#2f7bf6))}
.mbth-knob{display:block;flex:0 0 auto;width:20px;height:20px;border-radius:50%;background:#fff;box-shadow:0 1px 4px rgba(0,0,0,.28);transition:transform .18s}
.mbth-switch.on .mbth-knob{transform:translateX(20px)}
.mbth-switch:focus-visible{box-shadow:0 0 0 3px color-mix(in oklab,var(--brand,var(--primary,#2f7bf6)) 25%,transparent)}
.mbth-icon-row{display:flex;align-items:center;gap:9px;flex-wrap:wrap;margin-top:11px}
.mbth-icon-label{font-size:.78rem;color:var(--text-muted,var(--text-light,#777));min-width:4.3em}
.mbth-seg{display:inline-flex;gap:2px;padding:3px;border-radius:999px;background:var(--surface-sunken,rgba(127,127,127,.06))}
.mbth-seg .mud-btn{border:none;background:transparent;border-radius:999px;padding:5px 13px;font-size:.76rem;color:var(--text-muted,var(--text-light,#777))}
.mbth-seg .mud-btn.on{background:var(--brand,var(--primary,#2f7bf6));color:var(--on-brand,#fff)}
.mbth-pairbar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:9px}
.mbth-pairtext{min-width:0;flex:1 1 240px}
.mbth-pairtitle{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.mbth-pairtext b{display:block;font-size:.9rem}
.mbth-pairstate{display:inline-block;font-size:.68rem;line-height:1.4;padding:2px 8px;border-radius:999px;background:var(--surface-sunken,rgba(127,127,127,.06));color:var(--text-muted,var(--text-light,#777));font-variant-numeric:tabular-nums}
.mbth-pairstate.on{background:color-mix(in oklab,var(--brand,var(--primary,#2f7bf6)) 14%,transparent);color:var(--brand,var(--primary,#2f7bf6))}
.mbth-pairtext span{display:block;font-size:.7rem;color:var(--text-muted,var(--text-light,#777));line-height:1.4;margin-top:2px}
.mbth-pairbtn{flex:0 0 auto}
.mbth-pairbtn.on{background:color-mix(in oklab,var(--brand,var(--primary,#2f7bf6)) 14%,transparent);border-color:color-mix(in oklab,var(--brand,var(--primary,#2f7bf6)) 45%,transparent);color:var(--brand,var(--primary,#2f7bf6))}
.mbth-devices{display:grid;gap:9px}
.mbth-device{padding:12px 14px}
.mbth-device-inner{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.mbth-avatar{width:42px;height:42px;border-radius:50%;display:flex;align-items:center;justify-content:center;flex:0 0 auto;font-weight:700;color:var(--brand,var(--primary,#2f7bf6));background:color-mix(in oklab,var(--brand,var(--primary,#2f7bf6)) 12%,transparent)}
.mbth-avatar.on{color:var(--success,#2FBF71);background:color-mix(in oklab,var(--success,#2FBF71) 14%,transparent)}
.mbth-devinfo{min-width:0;flex:1 1 180px}
.mbth-devinfo b{display:block;font-size:.95rem;font-weight:650;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mbth-devinfo span{display:block;font-size:.72rem;color:var(--text-muted,var(--text-light,#777));margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mbth-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.mbth-sm{padding:5px 9px;font-size:.74rem}
.mbth-empty{padding:16px;text-align:center;color:var(--text-muted,var(--text-light,#777));font-size:.82rem}
.mbth-more summary{cursor:pointer;color:var(--text-muted,var(--text-light,#777));font-weight:600;font-size:.8rem}
.mbth-more .mud-rows{margin-top:7px}
@media(max-width:700px){.mbth-net-rates{grid-template-columns:1fr 1fr}.mbth-net-stats{grid-column:1/-1;justify-content:start;margin-top:4px}.mbth-battery{margin-left:0}}
`;

function isNum(v) { return typeof v === 'number' && isFinite(v); }
function firstChar(text) { return String(text || '?').slice(0, 1).toUpperCase(); }

return view.extend({
	load: getStatus,
	render: function(s) {
		if (!s) return E('p', {}, '无法读取蓝牙状态。');
		M.injectCss();
		var current = s;
		var notify = function(message) { ui.addNotification(null, E('p', {}, [message])); };
		var label = function(x) { return x === undefined || x === null || x === '' ? '--' : String(x); };
		var isTrue = function(v) { return v === true || v === 1 || v === '1'; };
		var dIcon = function(x) { return x.device_icon === 'headset' ? '耳机' : x.device_icon === 'phone' ? '手机' : '电脑'; };
		var airsimText = function(x) {
			if (!isTrue(x.airsim_running)) return '未运行';
			if (isTrue(x.airsim_ready)) return '就绪';
			if (isTrue(x.airsim_paired)) return '已配对';
			return '未配对';
		};
		var airsimColor = function(x) {
			if (!isTrue(x.airsim_running)) return 'var(--text-subtle,#aaa)';
			if (isTrue(x.airsim_ready)) return 'var(--success,#2FBF71)';
			if (isTrue(x.airsim_paired)) return 'var(--warning,#F2B544)';
			return 'var(--text-muted,#777)';
		};
		var batteryColor = function(level) {
			return level <= 15 ? 'var(--danger,#E25555)' : level <= 30 ? 'var(--warning,#F2B544)' : 'var(--brand,var(--primary,#2f7bf6))';
		};
		var fmtRate = function(bps) {
			if (!isNum(bps) || bps < 0) return '--';
			if (bps < 1024) return Math.round(bps) + ' B/s';
			if (bps < 1048576) return (bps / 1024).toFixed(1) + ' KB/s';
			return (bps / 1048576).toFixed(2) + ' MB/s';
		};
		var fmtBytes = function(bytes) {
			var n = Number(bytes) || 0;
			if (n < 1024) return Math.round(n) + ' B';
			if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
			if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB';
			return (n / 1073741824).toFixed(2) + ' GB';
		};
		var setText = function(node, text, color) {
			if (!node) return;
			node.textContent = text;
			if (color !== undefined) node.style.color = color;
		};

		var heroIcon = E('span', { class: 'mbth-icon' });
		heroIcon.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polyline points="6.5 6.5 17.5 17.5 12 23 12 1 17.5 6.5 6.5 17.5"/></svg>';
		var heroName = E('span', { class: 'mbth-name' });
		var heroDot = E('span', { class: 'mbth-dot' });
		var heroState = E('span');
		var battFill = E('span', { class: 'mbth-fill' });
		var battCap = E('span', { class: 'mbth-batt-cap' }, '--%');
		var battery = E('div', { class: 'mbth-battery' }, [
			E('span', { class: 'mbth-battery-icon' }, [
				E('span', { class: 'mbth-shell' }, [battFill]),
				E('span', { class: 'mbth-nub' })
			]),
			E('span', {}, [battCap, E('span', { class: 'mbth-batt-label' }, '本机电量')])
		]);
		var hero = E('div', { class: 'mud-card mbth-hero' }, [
			heroIcon,
			E('div', {}, [
				heroName,
				E('div', { class: 'mbth-state' }, [heroDot, heroState])
			]),
			battery
		]);

		var kpiConn = E('b', {}, '--'), kpiBnep = E('b', {}, '--'), kpiHfp = E('b', {}, '--'), kpiAirsim = E('b', {}, '--');
		var kpis = E('div', { class: 'mud-kpis mbth-kpis' }, [
			E('div', { class: 'mud-kpi' }, [kpiConn, E('span', {}, '连接 / 配对')]),
			E('div', { class: 'mud-kpi' }, [kpiBnep, E('span', {}, '共享客户端')]),
			E('div', { class: 'mud-kpi' }, [kpiHfp, E('span', {}, 'HFP 会话')]),
			E('div', { class: 'mud-kpi' }, [kpiAirsim, E('span', {}, 'AirSIM VoBLE')])
		]);

		var netDown = E('b', { class: 'mbth-rate-value' }, '--');
		var netUp = E('b', { class: 'mbth-rate-value' }, '--');
		var netBnep = E('b', {}, '--');
		var netTotal = E('b', {}, '--');
		var netChart = E('div', { class: 'mbth-chart' });
		var netCard = E('div', { class: 'mud-card' }, [
			E('div', { class: 'mbth-net-head' }, [
				E('div', {}, [E('b', { class: 'mbth-net-title' }, '实时吞吐'), E('span', { class: 'mbth-net-sub' }, 'PAN · br-lan')]),
				E('div', { class: 'mbth-legend' }, [
					E('span', {}, [E('i', { class: 'mbth-legend-dot down' }), '下载']),
					E('span', {}, [E('i', { class: 'mbth-legend-dot up' }), '上传'])
				])
			]),
			E('div', { class: 'mbth-net-rates' }, [
				E('div', { class: 'mbth-rate' }, [
					E('span', { class: 'mbth-arrow down' }, '↓'),
					E('div', {}, [netDown, E('span', { class: 'mbth-rate-label' }, '下载')])
				]),
				E('div', { class: 'mbth-rate' }, [
					E('span', { class: 'mbth-arrow up' }, '↑'),
					E('div', {}, [netUp, E('span', { class: 'mbth-rate-label' }, '上传')])
				]),
				E('div', { class: 'mbth-net-stats' }, [
					E('span', {}, 'BNEP 客户端'), netBnep,
					E('span', {}, '累计流量'), netTotal
				])
			]),
			netChart
		]);

		var switches = {};
		var refreshing = false;
		var refreshQueued = false;

		function statusWithTimeout() {
			return Promise.race([
				getStatus(),
				new Promise(function(_, reject) {
					setTimeout(function() { reject(new Error('状态查询超时')); }, 6000);
				})
			]);
		}

		function refresh() {
			if (refreshing) {
				refreshQueued = true;
				return Promise.resolve();
			}
			refreshing = true;
			return statusWithTimeout().then(function(x) {
				current = x;
				update(x);
			}).catch(function() {
				/* keep the previous state */
			}).then(function() {
				refreshing = false;
				if (refreshQueued) {
					refreshQueued = false;
					setTimeout(refresh, 0);
				}
			});
		}

		function run(button, promiseFactory, successMessage) {
			button.disabled = true;
			Promise.resolve().then(promiseFactory).then(function(response) {
				if (!response || !response.ok) throw new Error((response && response.error) || '操作失败');
				if (successMessage) notify(successMessage);
				return refresh();
			}).catch(function(error) {
				notify((error && error.message) || '操作失败');
				refresh();
			}).then(function() {
				button.disabled = false;
			});
		}

		function makeSwitch(key, title, subtitle, action) {
			var sw = E('button', {
				type: 'button', class: 'mbth-switch', role: 'switch', 'aria-checked': 'false'
			}, E('span', { class: 'mbth-knob' }));
			sw.addEventListener('click', function() {
				var next = !sw.classList.contains('on');
				sw.classList.toggle('on', next);
				sw.setAttribute('aria-checked', next ? 'true' : 'false');
				run(sw, action);
			});
			switches[key] = sw;
			var row = E('div', { class: 'mbth-toggle' }, [
				E('div', { class: 'mbth-toggle-text' }, [E('b', {}, title), E('span', {}, subtitle)]),
				sw
			]);
			row.addEventListener('click', function(event) {
				if (event.target === sw || sw.contains(event.target) || sw.disabled) return;
				sw.click();
			});
			return row;
		}

		var autoRow = makeSwitch('auto', '自动连接手机', '已配对设备靠近时自动重连', function() {
			return autoConnect(isTrue(current.auto_connect_enabled) ? 'off' : 'on');
		});
		var hfpRow = makeSwitch('hfp', 'HFP 主动连接', 'U30 作为手机耳机；AirSIM 通话时自动暂停', function() {
			return hfpAction(isTrue(current.hfp_enabled) ? 'off' : 'on');
		});
		var panRow = makeSwitch('pan', '蓝牙共享（U30→手机）', '通过 br-lan 的 DHCP/NAT 把 U30 网络分给手机', function() {
			return panAction(isTrue(current.pan_enabled) ? 'off' : 'on');
		});
		var batteryRow = makeSwitch('battery', 'BLE 电量服务', '通过 Battery Service 广播 U30 电量', function() {
			return batteryGatt(isTrue(current.battery_gatt_enabled) ? 'off' : 'on');
		});

		var iconButtons = {};
		var iconDefs = [['computer', '电脑'], ['phone', '手机'], ['headset', '耳机']];
		iconDefs.forEach(function(item) {
			var b = E('button', { type: 'button', class: 'mud-btn' }, item[1]);
			b.addEventListener('click', function() {
				if (current.device_icon === item[0]) return;
				run(b, function() { return deviceIcon(item[0]); });
			});
			iconButtons[item[0]] = b;
		});

		var controlsCard = E('div', { class: 'mud-card' }, [
			E('div', { class: 'mbth-switches' }, [autoRow, hfpRow, panRow, batteryRow]),
			E('div', { class: 'mbth-icon-row' }, [
				E('span', { class: 'mbth-icon-label' }, '设备图标'),
				E('div', { class: 'mbth-seg' }, [iconButtons.computer, iconButtons.phone, iconButtons.headset])
			]),
			E('div', { class: 'mud-note' }, 'HFP 主动连接让 U30 作为手机耳机；AirSIM 通话 active 时保护服务会暂停 HFP，避免抢占音频。蓝牙共享复用 br-lan 的 DHCP/NAT。'),
			E('div', { class: 'mud-note' }, '手机端只打开 MU300 设备详情里的“互联网访问”；不要同时打开手机自己的“蓝牙网络共享”——那是相反方向，两个 PAN 角色互斥，会让蓝牙网络断开。'),
			E('div', { class: 'mud-note' }, '设备图标只改变系统显示的类别；手机可能需要重新连接蓝牙才能刷新图标。')
		]);

		var pairBtn = E('button', { type: 'button', class: 'mud-btn mbth-pairbtn' }, '开放配对窗口');
		pairBtn.addEventListener('click', function() {
			run(pairBtn, function() { return pairWindow(isTrue(current.discoverable) ? 0 : 180); });
		});
		var pairCountdown = E('span', { class: 'mbth-pairstate' }, '未开放');
		var pairBar = E('div', { class: 'mud-card mbth-pairbar' }, [
			E('div', { class: 'mbth-pairtext' }, [
				E('div', { class: 'mbth-pairtitle' }, [E('b', {}, '配对窗口'), pairCountdown]),
				E('span', {}, '开放 180 秒；手机先忽略 MU300，再移除旧设备并重新配对，可刷新 Android Internet access 的 SDP 缓存')
			]),
			pairBtn
		]);

		var devices = E('div', { class: 'mbth-devices' });
		var moreAddress = E('span', { class: 'mud-v' }, '--');
		var moreClass = E('span', { class: 'mud-v' }, '--');
		var moreIcon = E('span', { class: 'mud-v' }, '--');
		var moreBlueBattery = E('span', { class: 'mud-v' }, '--');
		var moreHfp = E('span', { class: 'mud-v' }, '--');
		var moreGuard = E('span', { class: 'mud-v' }, '--');
		var morePan = E('span', { class: 'mud-v' }, '--');
		var moreAirsim = E('span', { class: 'mud-v' }, '--');
		var moreBleBattery = E('span', { class: 'mud-v' }, '--');
		var morePair = E('span', { class: 'mud-v' }, '--');
		var moreIdentity = E('span', { class: 'mud-v' }, '--');
		var row = function(name, node) {
			return E('div', { class: 'mud-r' }, [E('span', { class: 'mud-k' }, name), node]);
		};
		var more = E('div', { class: 'mud-card mbth-more' }, [
			E('details', {}, [
				E('summary', {}, '更多信息'),
				E('div', { class: 'mud-rows' }, [
					row('适配器', E('span', { class: 'mud-v', id: 'mbth-adapters' }, '--')),
					row('蓝牙地址', moreAddress),
					row('设备类别', moreClass),
					row('设备图标', moreIcon),
					row('BlueZ 电池插件', moreBlueBattery),
					row('HFP 主动连接', moreHfp),
					row('HFP 通话保护', moreGuard),
					row('蓝牙共享', morePan),
					row('AirSIM VoBLE', moreAirsim),
					row('AirSIM 身份', moreIdentity),
					row('BLE 电量广播', moreBleBattery),
					row('配对窗口', morePair)
				])
			])
		]);
		var adaptersNode = more.querySelector('#mbth-adapters');

		var prevNet = null;
		var netHistory = [];
		var lastDown = null;
		var lastUp = null;
		var pairRemaining = 0;
		var pairSyncAt = 0;

		function updatePairCountdown() {
			var remaining = Math.max(0, pairRemaining - Math.floor((Date.now() - pairSyncAt) / 1000));
			if (isTrue(current.discoverable) && remaining > 0) {
				pairCountdown.textContent = '剩余 ' + remaining + ' 秒';
				pairCountdown.classList.add('on');
			} else if (isTrue(current.discoverable)) {
				pairCountdown.textContent = '可被发现';
				pairCountdown.classList.add('on');
			} else {
				pairCountdown.textContent = '未开放';
				pairCountdown.classList.remove('on');
			}
		}

		function drawNetwork() {
			while (netChart.firstChild) netChart.removeChild(netChart.firstChild);
			if (netHistory.length < 2) {
				netChart.appendChild(E('div', { class: 'mbth-chart-empty' }, '正在采样蓝牙网络速度…'));
				return;
			}
			var now = Date.now() / 1000;
			var start = now - 120;
			var samples = netHistory.filter(function(p) { return p.t >= start; });
			if (samples.length < 2) samples = netHistory.slice(-2);
			var W = Math.max(300, Math.floor(netChart.clientWidth || 600));
			var H = 154;
			var ns = 'http://www.w3.org/2000/svg';
			var svg = document.createElementNS(ns, 'svg');
			svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
			svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
			svg.style.width = '100%'; svg.style.height = H + 'px'; svg.style.display = 'block';
			var left = 48, right = W - 10, top = 10, bottom = H - 25;
			var max = 1024;
			samples.forEach(function(p) { max = Math.max(max, p.down, p.up); });
			function y(v) { return bottom - Math.min(1, v / max) * (bottom - top); }
			function line(yy) {
				var e = document.createElementNS(ns, 'line');
				e.setAttribute('x1', left); e.setAttribute('x2', right);
				e.setAttribute('y1', yy); e.setAttribute('y2', yy);
				e.style.stroke = 'var(--hairline, var(--border, #888))'; e.style.strokeWidth = '1';
				svg.appendChild(e);
			}
			function text(x, yy, t, anchor) {
				var e = document.createElementNS(ns, 'text');
				e.setAttribute('x', x); e.setAttribute('y', yy);
				e.setAttribute('font-size', '12'); e.setAttribute('text-anchor', anchor || 'start');
				e.style.fill = 'var(--text-muted, var(--text-light, #777))'; e.style.fontFamily = 'inherit';
				e.textContent = t; svg.appendChild(e);
			}
			line(top); line((top + bottom) / 2); line(bottom);
			text(4, top + 4, fmtRate(max)); text(4, (top + bottom) / 2 + 4, fmtRate(max / 2)); text(4, bottom + 4, '0');
			text(left, bottom + 19, '2 分钟前', 'start');
			text(right, bottom + 19, '现在', 'end');
			function px(p) { return left + Math.max(0, Math.min(1, (p.t - start) / 120)) * (right - left); }
			function path(d, color, fill) {
				var p = document.createElementNS(ns, 'path');
				p.setAttribute('d', d);
				p.style.fill = fill ? color : 'none';
				p.style.fillOpacity = fill ? '0.10' : '';
				p.style.stroke = color; p.style.strokeWidth = '2'; p.style.strokeLinecap = 'round'; p.style.strokeLinejoin = 'round';
				svg.appendChild(p);
			}
			function drawSeries(key, color) {
				var d = '';
				samples.forEach(function(p, i) { d += (i ? 'L' : 'M') + px(p).toFixed(1) + ' ' + y(p[key]).toFixed(1); });
				if (!d) return;
				path(d + 'L' + px(samples[samples.length - 1]).toFixed(1) + ' ' + bottom + 'L' + px(samples[0]).toFixed(1) + ' ' + bottom + 'Z', color, true);
				path(d, color, false);
			}
			drawSeries('down', 'var(--brand,var(--primary,#2f7bf6))');
			drawSeries('up', 'var(--success,#2FBF71)');
			netChart.appendChild(svg);
		}

		function renderDevices(x) {
			while (devices.firstChild) devices.removeChild(devices.firstChild);
			var paired = x.paired || [];
			if (!paired.length) {
				devices.appendChild(E('div', { class: 'mud-card mbth-empty' }, '没有已配对设备。打开配对窗口后，从手机蓝牙设置配对 MU300。'));
				return;
			}
			paired.forEach(function(d) {
				var name = d.name || '未知设备';
				devices.appendChild(E('div', { class: 'mud-card mbth-device' }, [
					E('div', { class: 'mbth-device-inner' }, [
						E('span', { class: 'mbth-avatar' + (d.connected ? ' on' : '') }, [firstChar(name)]),
						E('div', { class: 'mbth-devinfo' }, [
							E('b', {}, [name]),
							E('span', {}, [d.mac + ' · ' + (d.connected ? '已连接' : '已配对')])
						]),
						E('div', { class: 'mbth-actions' }, [
							makeDeviceButton(d, d.connected ? '断开' : '连接', d.connected ? 'disconnect' : 'connect'),
							makeDeviceButton(d, d.trusted ? '取消信任' : '信任', d.trusted ? 'untrust' : 'trust'),
							makeDeviceButton(d, '移除', 'remove', true)
						])
					])
				]));
			});
		}

		function makeDeviceButton(d, text, action, danger) {
			var b = E('button', { type: 'button', class: 'mud-btn mbth-sm' + (danger ? ' warn' : '') }, text);
			b.addEventListener('click', function() {
				if (action === 'remove' && !window.confirm('移除设备 ' + (d.name || d.mac) + '？')) return;
				run(b, function() { return deviceAction(d.mac, action); }, action === 'remove' ? '设备已移除' : null);
			});
			return b;
		}

		function updateNetwork(x) {
			var now = Date.now() / 1000;
			var rx = Number(x.pan_rx_bytes) || 0;
			var tx = Number(x.pan_tx_bytes) || 0;
			if (!prevNet) {
				prevNet = { t: now, rx: rx, tx: tx };
				netHistory.push({ t: now, down: 0, up: 0 });
				lastDown = 0; lastUp = 0;
			} else {
				var dt = now - prevNet.t;
				if (dt >= 0.8) {
					if (dt <= 15) {
						var down = Math.max(0, (rx - prevNet.rx) / dt);
						var up = Math.max(0, (tx - prevNet.tx) / dt);
						lastDown = down; lastUp = up;
						netHistory.push({ t: now, down: down, up: up });
						if (netHistory.length > 125) netHistory.shift();
					}
					prevNet = { t: now, rx: rx, tx: tx };
				}
			}
			setText(netDown, fmtRate(lastDown));
			setText(netUp, fmtRate(lastUp));
			setText(netBnep, String(x.pan_connections || 0));
			setText(netTotal, '↓ ' + fmtBytes(rx) + ' / ↑ ' + fmtBytes(tx));
			drawNetwork();
		}

		function update(x) {
			setText(heroName, x.alias || 'MU300');
			heroDot.classList.toggle('on', isTrue(x.powered));
			setText(heroState, isTrue(x.powered) ? ('蓝牙已开启' + (isTrue(x.discoverable) ? ' · 可被发现' : '')) : '蓝牙已关闭');

			if (isNum(x.battery)) {
				battFill.style.width = Math.max(0, Math.min(100, x.battery)) + '%';
				battFill.style.background = batteryColor(x.battery);
				setText(battCap, x.battery + '%');
			} else {
				battFill.style.width = '0%';
				setText(battCap, '--%');
			}

			var paired = x.paired || [];
			var connected = paired.filter(function(d) { return d.connected; }).length;
			setText(kpiConn, connected + ' / ' + paired.length);
			setText(kpiBnep, String(x.pan_connections || 0));
			setText(kpiHfp, String(x.hfp_connections || 0));
			setText(kpiAirsim, airsimText(x), airsimColor(x));

			switches.auto.classList.toggle('on', isTrue(x.auto_connect_enabled));
			switches.auto.setAttribute('aria-checked', isTrue(x.auto_connect_enabled) ? 'true' : 'false');
			switches.auto.title = isTrue(x.auto_connect) ? '自动连接服务运行中' : '自动连接服务未运行';
			switches.hfp.classList.toggle('on', isTrue(x.hfp_enabled));
			switches.hfp.setAttribute('aria-checked', isTrue(x.hfp_enabled) ? 'true' : 'false');
			switches.hfp.title = isTrue(x.hfp_running) ? 'HFP profile 运行中' : 'HFP profile 已停止';
			switches.pan.classList.toggle('on', isTrue(x.pan_enabled));
			switches.pan.setAttribute('aria-checked', isTrue(x.pan_enabled) ? 'true' : 'false');
			switches.pan.title = isTrue(x.pan_running) ? 'NAP 服务运行中' : 'NAP 服务已停止';
			switches.battery.classList.toggle('on', isTrue(x.battery_gatt_enabled));
			switches.battery.setAttribute('aria-checked', isTrue(x.battery_gatt_enabled) ? 'true' : 'false');
			switches.battery.title = isTrue(x.battery_gatt_running) ? 'BLE 电量服务运行中' : 'BLE 电量服务已停止';

			iconDefs.forEach(function(item) {
				iconButtons[item[0]].classList.toggle('on', x.device_icon === item[0]);
			});

			pairBtn.classList.toggle('on', isTrue(x.discoverable));
			pairBtn.textContent = isTrue(x.discoverable) ? '关闭配对窗口' : '开放配对窗口';
			pairRemaining = Math.max(0, Number(x.pair_remaining) || 0);
			pairSyncAt = Date.now();
			updatePairCountdown();

			setText(adaptersNode, (x.controllers || []).join('、') || '未注册');
			setText(moreAddress, label(x.address));
			setText(moreClass, label(x.device_class));
			setText(moreIcon, dIcon(x));
			setText(moreBlueBattery, isTrue(x.bluez_battery_disabled) ? '已禁用（-P battery）' : '启用');
			setText(moreHfp, (isTrue(x.hfp_running) ? '运行中' : '已停止') + ' · ' + (x.hfp_connections || 0) + ' 个会话');
			setText(moreGuard, isTrue(x.hfp_guard_running) ? '运行中' : '未运行');
			setText(morePan, (isTrue(x.pan_running) ? '运行中' : '已停止') + ' · ' + (x.pan_bridge || 'br-lan') + ' · ' + (x.pan_connections || 0) + ' 个 BNEP');
			setText(moreAirsim, (isTrue(x.airsim_running) ? '运行中' : '未运行') + ' · ' + airsimText(x));
			setText(moreIdentity, x.airsim_identity || '--');
			setText(moreBleBattery, isTrue(x.battery_gatt_running) ? '运行中' : '已停止');
			setText(morePair, isTrue(x.discoverable) ? '可被发现' : '关闭');

			updateNetwork(x);
			renderDevices(x);
		}

		update(s);
		setTimeout(drawNetwork, 0);
		setInterval(refresh, 1000);
		setInterval(updatePairCountdown, 1000);

		return E('div', { class: 'mud' }, [
			E('style', {}, CSS),
			E('div', { class: 'mud-sec' }, [E('h3', {}, '蓝牙'), hero, kpis]),
			E('div', { class: 'mud-sec' }, [E('h3', {}, '蓝牙共享'), netCard]),
			E('div', { class: 'mud-sec' }, [E('h3', {}, '控制'), controlsCard]),
			E('div', { class: 'mud-sec' }, [E('h3', {}, '配对与设备'), pairBar, devices]),
			E('div', { class: 'mud-sec' }, [E('h3', {}, '更多'), more])
		]);
	}
});
