"""Everything the program code (kept outside the exe so it can be updated) may import.

Listed here so PyInstaller packs it: the code itself is not analysed. A few spare stdlib modules let
small updates use them without a new exe."""
# flake8: noqa
import base64, binascii, bisect, bz2, calendar, codecs, collections, concurrent.futures, contextlib, copy
import csv, ctypes, dataclasses, datetime, difflib, email.utils, enum, fnmatch, functools, glob, gzip, hashlib
import heapq, hmac, html, html.parser, http.client, http.cookiejar, http.server, io, ipaddress, itertools, json
import locale, logging, lzma, math, mimetypes, operator, os, pathlib, pickle, platform, pprint, queue, random, re
import secrets, selectors, shlex, shutil, signal, socket, sqlite3, ssl, statistics, string, struct, subprocess
import tarfile, tempfile, textwrap, threading, time, tkinter, tkinter.filedialog, traceback, typing, unicodedata
import urllib.parse, urllib.request, uuid, weakref, xml.etree.ElementTree, zipfile, zlib
import certifi, yt_dlp, yt_dlp.utils, yt_dlp_ejs
