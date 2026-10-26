"""Manage only this project's loopback MySQL; credentials stay in Keychain.

Run with product-api/.venv/bin/python. Never reads a production .env file.
"""
import argparse
import os
from pathlib import Path
import secrets
import shlex
import socket
import subprocess
import sys
import time
import uuid

import pymysql


API = Path(__file__).resolve().parents[1]
BASE = Path.home() / 'Library' / 'Application Support' / 'product-archive-mysql80'
DATA = BASE / 'data'
SOCKET = BASE / 'mysql.sock'
PID = BASE / 'mysqld.pid'
LOG = BASE / 'mysqld.log'
CONFIG = Path(__file__).with_name('my.cnf')
SERVICE = 'product-archive-local-mysql-test'
PORT = 3307
PREFIX = Path('/opt/homebrew/opt/mysql@8.0')


def keychain(account, password=None):
    if password is None:
        proc = subprocess.run(['/usr/bin/security', 'find-generic-password', '-s', SERVICE,
                               '-a', account, '-w'], capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError('钥匙串读取失败；请核对授权及项目，不输出凭据详情')
        return proc.stdout.rstrip('\n')
    # Interactive stdin keeps the password out of process argv and shell history.
    command = shlex.join(['add-generic-password', '-s', SERVICE, '-a', account, '-w', password])
    proc = subprocess.run(['/usr/bin/security', '-i'], input=command + '\n',
                          capture_output=True, text=True)
    if proc.returncode or keychain(account) != password:
        raise RuntimeError('钥匙串存储或回读失败，停止初始化')


def connect(account='product_test', password=None, bootstrap=False):
    options = dict(user=account, password=password if password is not None else keychain(account),
                   charset='utf8mb4', autocommit=True, connect_timeout=3,
                   read_timeout=10, write_timeout=10)
    if account == 'root' or bootstrap:
        options['unix_socket'] = str(SOCKET)
    else:
        options.update(host='127.0.0.1', port=PORT)
    return pymysql.connect(**options)


def require_identity(connection):
    with connection.cursor() as cursor:
        cursor.execute('SELECT @@datadir,@@port,VERSION()')
        datadir, port, version = cursor.fetchone()
    if Path(datadir).resolve() != DATA.resolve() or port != PORT or not version.startswith('8.0.'):
        raise RuntimeError('拒绝操作：不是专用本机MySQL8.0数据目录/端口')
    return version


def listening():
    with socket.socket() as probe:
        return probe.connect_ex(('127.0.0.1', PORT)) == 0


def launch(bootstrap=False):
    if not (PREFIX / 'bin/mysqld').is_file():
        raise RuntimeError('请先安装Homebrew mysql@8.0')
    if listening():
        if bootstrap:
            raise RuntimeError('3307已占用，拒绝初始化')
        with connect() as connection:
            require_identity(connection)
        print('专用MySQL已运行，不重复启动')
        return
    args = [str(PREFIX / 'bin/mysqld'), '--defaults-file=' + str(CONFIG),
            '--basedir=' + str(PREFIX), '--datadir=' + str(DATA),
            '--socket=' + str(SOCKET), '--pid-file=' + str(PID), '--log-error=' + str(LOG)]
    if bootstrap:
        args.append('--skip-networking')
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('MySQL启动失败，请检查专用日志（本脚本不自动输出日志）')
        try:
            with connect('root', '' if bootstrap else None) as connection:
                if not bootstrap:
                    require_identity(connection)
            print('MySQL启动成功（初始化阶段无TCP）' if bootstrap else 'MySQL8.0已启动：127.0.0.1:3307')
            return
        except pymysql.MySQLError:
            time.sleep(0.3)
    raise RuntimeError('MySQL启动超时，检查专用日志；不重复初始化')


def shutdown(password=None, bootstrap=False):
    with connect('root', password, bootstrap) as connection:
        if not bootstrap:
            require_identity(connection)
        with connection.cursor() as cursor:
            cursor.execute('SHUTDOWN')
    deadline = time.monotonic() + 30
    while PID.exists() and time.monotonic() < deadline:
        time.sleep(0.2)
    if PID.exists():
        raise RuntimeError('停止超时，不强制杀进程，请检查专用日志')


def initialize():
    if DATA.exists() or SOCKET.exists() or listening():
        raise RuntimeError('已有目录/套接字或3307占用，拒绝覆盖；使用status核对')
    BASE.mkdir(parents=True, exist_ok=True, mode=0o700)
    BASE.chmod(0o700)
    DATA.mkdir(mode=0o700)
    proc = subprocess.run([str(PREFIX / 'bin/mysqld'), '--no-defaults',
                           '--basedir=' + str(PREFIX), '--datadir=' + str(DATA),
                           '--initialize-insecure'], capture_output=True)
    if proc.returncode:
        raise RuntimeError('数据目录初始化失败；保留目录供核对，不自动删除重试')
    root_password = secrets.token_hex(32)
    test_password = secrets.token_hex(32)
    # Do not overwrite an existing credential: a partial setup requires inspection.
    for account in ('root', 'product_test'):
        existing = subprocess.run(['/usr/bin/security', 'find-generic-password',
                                   '-s', SERVICE, '-a', account], capture_output=True)
        if existing.returncode == 0:
            raise RuntimeError('存在同名钥匙串项目，拒绝覆盖，请先核对历史安装')
    keychain('root', root_password)
    keychain('product_test', test_password)
    launch(bootstrap=True)
    secured = False
    try:
        with connect('root', '', True) as connection:
            with connection.cursor() as cursor:
                cursor.execute("ALTER USER 'root'@'localhost' IDENTIFIED BY %s", (root_password,))
                secured = True
                cursor.execute("CREATE USER 'product_test'@'127.0.0.1' IDENTIFIED BY %s", (test_password,))
                for pattern in ('codex\\_bulk\\_%', 'codex\\_product\\_app\\_%', 'codex\\_product\\_schema\\_%'):
                    cursor.execute('GRANT ALL PRIVILEGES ON `' + pattern + '`.* TO '
                                   "'product_test'@'127.0.0.1'")
    finally:
        shutdown(root_password if secured else '', bootstrap=True)
    print('专用目录初始化完成；两账号密码已存钥匙串，未注册开机启动')
    launch()
    status()


def status():
    with connect() as connection:
        version = require_identity(connection)
        with connection.cursor() as cursor:
            cursor.execute('SELECT @@bind_address')
            bind = cursor.fetchone()[0]
            cursor.execute('SHOW DATABASES')
            databases = [row[0] for row in cursor.fetchall()]
            cursor.execute('SHOW GRANTS')
            grant_count = len(cursor.fetchall())
    print('版本：' + version + '；监听：' + bind + ':' + str(PORT))
    print('数据目录：' + str(DATA))
    print('测试账号已连接；授权条目：' + str(grant_count))
    print('测试账号可见数据库：' + ', '.join(databases))


def verify():
    """Small installation acceptance test, not the project's integration suite."""
    dbname = 'codex_bulk_' + uuid.uuid4().hex[:12]
    with connect('root') as root:
        require_identity(root)
        with root.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM mysql.user WHERE User='' OR "
                           "(User IN ('root','product_test') AND authentication_string='')")
            if cursor.fetchone()[0]:
                raise RuntimeError('发现匿名或未设密账号，停止验收')
            cursor.execute("SELECT COUNT(*) FROM mysql.user WHERE User='root' AND Host<>'localhost'")
            if cursor.fetchone()[0]:
                raise RuntimeError('管理员账号存在非本机来源，停止验收')
    with connect() as connection:
        require_identity(connection)
        with connection.cursor() as cursor:
            cursor.execute('SHOW GRANTS')
            grants = [row[0] for row in cursor.fetchall()]
            if len(grants) != 4 or not any('GRANT USAGE ON *.*' in row for row in grants):
                raise RuntimeError('测试账号授权与专用库模式不符')
            cursor.execute('CREATE DATABASE `' + dbname + '`')
            try:
                cursor.execute('CREATE TABLE `' + dbname + '`.smoke (id INT PRIMARY KEY) ENGINE=InnoDB')
                connection.begin()
                cursor.execute('INSERT INTO `' + dbname + '`.smoke VALUES (1)')
                connection.rollback()
                cursor.execute('SELECT COUNT(*) FROM `' + dbname + '`.smoke')
                if cursor.fetchone()[0] != 0:
                    raise RuntimeError('安装冒烟事务回滚异常')
            finally:
                cursor.execute('DROP DATABASE `' + dbname + '`')
    try:
        unexpected = connect(password='deliberately-invalid-installation-smoke-password')
    except pymysql.err.OperationalError as exc:
        if exc.args[0] != 1045:
            raise RuntimeError('错误密码检查遇到非鉴权错误') from None
    else:
        unexpected.close()
        raise RuntimeError('错误密码未被拒绝')
    print('安装验收通过：账号设密、错误密码拒绝、测试库创建/回滚/删除；冒烟库已删除')


def run_tests():
    with connect() as connection:
        require_identity(connection)
    env = os.environ.copy()
    # Never inherit production or test-target credentials from the parent shell.
    for name in list(env):
        if name.startswith(('MYSQL_TEST_', 'READ_DB_', 'WRITE_DB_', 'DELETE_DB_', 'JDY_', 'BULK_IMPORT_')) or name in ('DB_HOST', 'DB_PORT', 'DB_NAME', 'READ_API_TOKEN'):
            del env[name]
    env.update(MYSQL_TEST_ALLOW_CREATE_DROP='YES', MYSQL_TEST_HOST='127.0.0.1',
               MYSQL_TEST_PORT=str(PORT), MYSQL_TEST_USER='product_test',
               MYSQL_TEST_PASSWORD=keychain('product_test'))
    print('仅运行三组数据库集成测试，测试库由测试代码创建和清理', flush=True)
    result = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests',
                             '-p', 'test_*mysql.py', '-v'], cwd=API, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    # Defensive redaction: driver exceptions must never expose the test password.
    print(result.stdout.replace(env['MYSQL_TEST_PASSWORD'], '[REDACTED]'), end='')
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('init', 'start', 'stop', 'status', 'verify', 'test'))
    action = parser.parse_args().action
    if action == 'init':
        initialize()
    elif action == 'start':
        launch()
    elif action == 'stop':
        shutdown()
        print('MySQL已停止；安装、数据目录和钥匙串均保留')
    elif action == 'status':
        status()
    elif action == 'verify':
        verify()
    else:
        return run_tests()
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        # No driver tracebacks: they may contain sensitive connection details.
        print('操作未完成：' + (str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__), file=sys.stderr)
        sys.exit(1)
