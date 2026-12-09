<?php
require_once __DIR__.'/api/config.php';
$allowed=['dashboard.html','dokter.html','jadwalDokter.html','artikel.html','promo.html','reels.html'];
$file=$_GET['file']??'';
if(!in_array($file,$allowed,true) || empty($_SESSION['rsi_user_id'])) {
    $base=rtrim(dirname($_SERVER['SCRIPT_NAME']),'/'); header('Location: '.($base===''?'':$base).'/login.html');
exit;
}
$full=__DIR__.'/'.$file;
if(!is_file($full)){http_response_code(404);exit('Halaman tidak ditemukan.');}
header('Content-Type: text/html; charset=utf-8');
readfile($full);
