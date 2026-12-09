<?php
function read_env_file(string $file): array {
    $result=[];
    if(!is_file($file)) return $result;
    foreach(file($file, FILE_IGNORE_NEW_LINES|FILE_SKIP_EMPTY_LINES) as $line) {
        $line=trim($line); if($line===''||str_starts_with($line,'#')||!str_contains($line,'=')) continue;
        [$k,$v]=explode('=',$line,2); $result[trim($k)]=trim(trim($v),"'\"");
    }
    return $result;
}
$env=read_env_file(__DIR__.'/.env');
function setting(string $key,string $fallback=''): string {
    global $env; return (string)(getenv($key)!==false ? getenv($key) : ($env[$key]??$fallback));
}
define('DB_HOST',setting('RSI_DB_HOST',setting('DB_HOST','localhost')));
define('DB_PORT',setting('RSI_DB_PORT',setting('DB_PORT','3306')));
define('DB_NAME',setting('RSI_DB_NAME',setting('DB_NAME','web-rsi')));
define('DB_USER',setting('RSI_DB_USER',setting('DB_USER','root')));
define('DB_PASSWORD',setting('RSI_DB_PASSWORD',setting('DB_PASSWORD','')));
define('COOKIE_SECURE',filter_var(setting('RSI_COOKIE_SECURE','false'),FILTER_VALIDATE_BOOLEAN));
session_name('rsi_session');
session_set_cookie_params(['lifetime'=>8*3600,'path'=>'/','secure'=>COOKIE_SECURE,'httponly'=>true,'samesite'=>'Strict']);
if(session_status()!==PHP_SESSION_ACTIVE) session_start();
header('X-Content-Type-Options: nosniff');
