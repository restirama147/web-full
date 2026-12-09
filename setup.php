<?php
require_once __DIR__.'/api/config.php';
if($_SERVER['REQUEST_METHOD']!=='POST') {
    echo '<h2>Setup akun admin RSI</h2><form method="post"><label>Username <input name="username" value="aisya" required></label><br><label>Password (minimal 8 karakter) <input name="password" type="password" minlength="8" required></label><br><button>Buat akun admin</button></form><p>Jalankan setup hanya setelah mengimpor database.sql. Hapus setup.php setelah akun dibuat.</p>'; exit;
}
$user=trim($_POST['username']??''); $pass=$_POST['password']??'';
if(!$user||strlen($pass)<8) die('Username wajib dan password minimal 8 karakter.');
try {
    $pdo=new PDO('mysql:host='.DB_HOST.';port='.DB_PORT.';dbname='.DB_NAME.';charset=utf8mb4',DB_USER,DB_PASSWORD,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION]);
    $count=(int)$pdo->query('SELECT COUNT(*) FROM users')->fetchColumn();
    if($count>0) die('Sudah ada user. Setup ditolak.');
    $q=$pdo->prepare('INSERT INTO users(id,username,password_hash,role,created_at) VALUES(?,?,?,?,?)');
    $q->execute(['user-'.bin2hex(random_bytes(16)),$user,password_hash($pass,PASSWORD_DEFAULT),'admin',gmdate('Y-m-d\TH:i:s\Z')]);
    echo 'Admin berhasil dibuat. Hapus file setup.php sekarang.';
} catch(Throwable $e) { http_response_code(500); echo 'Setup gagal. Pastikan database dan tabel sudah dibuat.'; }
