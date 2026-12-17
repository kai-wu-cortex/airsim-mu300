'use strict';
'require view';
'require view.airsim.ui as ui';
'require view.airsim.extensions as extensions';
return view.extend({render:function(){var p=extensions.render("bluetooth");return ui.page("bluetooth","蓝牙在这儿。","开关、已配对设备与扫描；HFP 主动连接、BLE 电池、Android Bluetooth PAN 与 VoBLE 网关见可选蓝牙配件包。",p.cards,null,p.feedback);},handleSaveApply:null,handleSave:null,handleReset:null});
