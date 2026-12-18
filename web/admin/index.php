<?php
require_once __DIR__ . '/../config/auth.php';
start_sess();
if (!is_admin()) { header('Location: login.php'); exit; }
$data = load_data(); $msg = '';
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $act = $_POST['act'] ?? '';
    if ($act === 'add') {
        $id = preg_replace('/[^a-z0-9_-]/','', strtolower(trim($_POST['id'] ?? '')));
        if ($id==='') $msg='ID 不能為空(只可英文/數字)';
        else { $data['tabs'][] = ['id'=>$id,'name'=>trim($_POST['name'])?:$id,
            'icon'=>trim($_POST['icon'])?:'📄','src'=>trim($_POST['src']),
            'enabled'=>true,'public'=>false,'password_hash'=>null];
            save_data($data); $msg='已新增分頁'; }
    } elseif ($act==='update') {
        foreach ($data['tabs'] as &$t) if ($t['id']===$_POST['id']) {
            $t['name']=trim($_POST['name']); $t['icon']=trim($_POST['icon'])?:'📄';
            $t['src']=trim($_POST['src']); $t['enabled']=isset($_POST['enabled']);
            $t['public']=isset($_POST['public']); } unset($t);
        save_data($data); $msg='已更新';
    } elseif ($act==='setpw') {
        $pw=$_POST['password'];
        foreach ($data['tabs'] as &$t) if ($t['id']===$_POST['id'])
            $t['password_hash']=$pw===''?null:password_hash($pw,PASSWORD_DEFAULT);
        unset($t); save_data($data); $msg=$pw===''?'已清除(void)密碼':'已設定密碼';
    } elseif ($act==='delete') {
        $data['tabs']=array_values(array_filter($data['tabs'],fn($t)=>$t['id']!==$_POST['id']));
        save_data($data); $msg='已刪除';
    } elseif ($act==='adminpw') {
        $data['admin']['password_hash']=password_hash($_POST['password'],PASSWORD_DEFAULT);
        save_data($data); $msg='已更改管理員密碼';
    }
}
?>
<!doctype html><html lang="zh-HK"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>管理台</title><link rel="stylesheet" href="../assets/style.css">
<style>body{display:block;height:auto;overflow:auto}</style></head><body>
<div class="admin">
<h1>⚙️ 分頁管理</h1>
<p><a class="btn" href="../index.php">← 主頁</a> <a class="btn" href="../logout.php">登出</a></p>
<?php if($msg):?><div class="msg"><?=htmlspecialchars($msg)?></div><?php endif;?>
<h2>現有分頁</h2>
<table><tr><th>ID</th><th>設定</th><th>狀態</th><th>密碼</th><th></th></tr>
<?php foreach($data['tabs'] as $t):?>
<tr><td><code><?=htmlspecialchars($t['id'])?></code></td>
<td><form class="inline" method="post">
  <input type="hidden" name="act" value="update">
  <input type="hidden" name="id" value="<?=htmlspecialchars($t['id'])?>">
  <input type="text" name="icon" value="<?=htmlspecialchars($t['icon'])?>" style="width:40px">
  <input type="text" name="name" value="<?=htmlspecialchars($t['name'])?>" style="width:110px">
  <input type="text" name="src" value="<?=htmlspecialchars($t['src'])?>" style="width:190px">
  <label><input type="checkbox" name="enabled" <?=!empty($t['enabled'])?'checked':''?>>啟用</label>
  <label><input type="checkbox" name="public" <?=!empty($t['public'])?'checked':''?>>公開</label>
  <button>儲存</button></form></td>
<td><?=!empty($t['public'])?'🌐公開':(!empty($t['password_hash'])?'🔒有密碼':'⛔僅管理員')?></td>
<td>
  <form class="inline" method="post">
   <input type="hidden" name="act" value="setpw"><input type="hidden" name="id" value="<?=htmlspecialchars($t['id'])?>">
   <input type="password" name="password" placeholder="新密碼" style="width:100px"><button>設定</button></form>
  <form class="inline" method="post" onsubmit="return confirm('清除此密碼?')">
   <input type="hidden" name="act" value="setpw"><input type="hidden" name="id" value="<?=htmlspecialchars($t['id'])?>">
   <input type="hidden" name="password" value=""><button>清除</button></form>
</td>
<td><form class="inline" method="post" onsubmit="return confirm('刪除?')">
   <input type="hidden" name="act" value="delete"><input type="hidden" name="id" value="<?=htmlspecialchars($t['id'])?>">
   <button>刪除</button></form></td></tr>
<?php endforeach;?></table>
<h2>➕ 新增分頁</h2>
<form method="post"><input type="hidden" name="act" value="add">
 ID <input type="text" name="id" placeholder="mb" required>
 圖示 <input type="text" name="icon" placeholder="📊" style="width:50px">
 名稱 <input type="text" name="name" placeholder="MB 工具">
 來源 <input type="text" name="src" placeholder="tabs/mb/MB.htm" style="width:200px">
 <button>新增</button></form>
<h2>🔑 更改管理員密碼</h2>
<form method="post"><input type="hidden" name="act" value="adminpw">
 <input type="password" name="password" placeholder="新管理員密碼" required><button>更改</button></form>
</div></body></html>
