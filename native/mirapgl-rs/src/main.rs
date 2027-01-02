// MiraPGL Native Standalone Runtime (v1.0.0)
// Zero Python. Zero Node. Zero external crates. Zero garbage collector.
// Pure-Rust stdlib: 5D SI/Electrical/Mars units, TMR, DTN, interval uncertainty,
// contracts, budgets, match, try/catch/finally, f-strings, slicing, structs,
// JSON encode/decode, CSV parse, FIPS 180-4 SHA-256, vectors, file/binary I/O, bitwise,
// and --json AI diagnostic mode.

use std::cell::Cell;
use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap, HashSet};
use std::env;
use std::fs::{self, OpenOptions};
#[cfg(not(target_arch = "wasm32"))]
use std::io::{self, BufRead};
use std::io::Write;
use std::path::Path;
#[cfg(not(target_arch = "wasm32"))]
use std::process;
use std::time::{SystemTime, UNIX_EPOCH};

// ============================================================================
// 1. Units & Dimensional Analysis: 5D (Length L, Time T, Mass M, Temp K, Current I)
// ============================================================================

type Dim = [i32; 5];
const DIM_NONE: Dim = [0, 0, 0, 0, 0];

// Single source of truth generated at compile time by build.rs from spec/units.json & spec/versions.json
include!(concat!(env!("OUT_DIR"), "/generated_spec.rs"));

fn is_unit(name: &str) -> bool {
    unit_def(name).is_some()
}

fn format_dim(d: Dim) -> String {
    match d {
        [1, 0, 0, 0, 0]   => "m".to_string(),
        [0, 1, 0, 0, 0]   => "s".to_string(),
        [0, 0, 1, 0, 0]   => "kg".to_string(),
        [0, 0, 0, 1, 0]   => "K".to_string(),
        [0, 0, 0, 0, 1]   => "A".to_string(),
        [1, -1, 0, 0, 0]  => "m/s".to_string(),
        [1, -2, 0, 0, 0]  => "m/s2".to_string(),
        [1, -2, 1, 0, 0]  => "N".to_string(),
        [2, -2, 1, 0, 0]  => "J".to_string(),
        [2, -3, 1, 0, 0]  => "W".to_string(),
        [-1, -2, 1, 0, 0] => "Pa".to_string(),
        [0, -1, 0, 0, 0]  => "Hz".to_string(),
        [2, -3, 1, 0, -1] => "V".to_string(),
        [2, -3, 1, 0, -2] => "ohm".to_string(),
        DIM_NONE          => "".to_string(),
        _ => {
            let labels = ["m", "s", "kg", "K", "A"];
            let mut parts = Vec::new();
            for i in 0..5 {
                if d[i] == 1 {
                    parts.push(labels[i].to_string());
                } else if d[i] != 0 {
                    parts.push(format!("{}^{}", labels[i], d[i]));
                }
            }
            if parts.is_empty() { "1".to_string() } else { parts.join("*") }
        }
    }
}

fn dim_add(a: Dim, b: Dim) -> Dim {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2], a[3] + b[3], a[4] + b[4]]
}

fn dim_sub(a: Dim, b: Dim) -> Dim {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2], a[3] - b[3], a[4] - b[4]]
}

fn dim_scale(a: Dim, exp: i32) -> Dim {
    [a[0] * exp, a[1] * exp, a[2] * exp, a[3] * exp, a[4] * exp]
}

fn lookup_unit_def(u: &str, custom: Option<&HashMap<String, (f64, Dim, f64)>>) -> Option<(f64, Dim, f64)> {
    let cu = canonical_unit(u);
    if let Some(map) = custom {
        if let Some(def) = map.get(cu) {
            return Some(*def);
        }
    }
    unit_def(cu)
}

#[derive(Clone, Debug)]
struct Quantity {
    si: f64,
    dim: Dim,
    unit: Option<String>,
}

#[allow(dead_code)]
impl Quantity {
    fn from_unit(val: f64, u: &str) -> Result<Self, String> {
        Self::from_unit_opt(val, u, None)
    }

    fn from_unit_opt(val: f64, u: &str, custom: Option<&HashMap<String, (f64, Dim, f64)>>) -> Result<Self, String> {
        let cu = canonical_unit(u);
        let (scale, dim, offset) = lookup_unit_def(cu, custom)
            .ok_or_else(|| format!("PYR-ERR-0001|UnitError: unknown unit '{}'", u))?;
        Ok(Self { si: val * scale + offset, dim, unit: Some(cu.to_string()) })
    }

    fn number(&self) -> f64 {
        self.number_opt(None)
    }

    fn number_opt(&self, custom: Option<&HashMap<String, (f64, Dim, f64)>>) -> f64 {
        if let Some(ref u) = self.unit {
            if let Some((scale, _, offset)) = lookup_unit_def(u, custom) {
                return (self.si - offset) / scale;
            }
        }
        self.si
    }

    fn to_unit(&self, target: &str) -> Result<Self, String> {
        self.to_unit_opt(target, None)
    }

    fn to_unit_opt(&self, target: &str, custom: Option<&HashMap<String, (f64, Dim, f64)>>) -> Result<Self, String> {
        let ct = canonical_unit(target);
        let (_, dim, _) = lookup_unit_def(ct, custom)
            .ok_or_else(|| format!("PYR-ERR-0001|UnitError: unknown unit '{}'", target))?;
        if dim != self.dim {
            return Err(format!(
                "PYR-ERR-0001|UnitError: cannot convert [{}] to {} ([{}])",
                format_dim(self.dim),
                target,
                format_dim(dim)
            ));
        }
        Ok(Self { si: self.si, dim: self.dim, unit: Some(ct.to_string()) })
    }

    fn rounded(&self, digits: i32) -> Self {
        self.rounded_opt(digits, None)
    }

    fn rounded_opt(&self, digits: i32, custom: Option<&HashMap<String, (f64, Dim, f64)>>) -> Self {
        let p = 10f64.powi(digits);
        let r = (self.number_opt(custom) * p).round() / p;
        if let Some(ref u) = self.unit {
            if let Some((scale, dim, offset)) = lookup_unit_def(u, custom) {
                return Self { si: r * scale + offset, dim, unit: Some(u.clone()) };
            }
        }
        Self { si: r, dim: self.dim, unit: self.unit.clone() }
    }

    fn display(&self) -> String {
        self.display_opt(None)
    }

    fn display_opt(&self, custom: Option<&HashMap<String, (f64, Dim, f64)>>) -> String {
        let v = self.number_opt(custom);
        let num = if (v - v.round()).abs() < 1e-9 && v.abs() < 1e9 {
            format!("{}", v.round() as i64)
        } else {
            format!("{:.4}", v).trim_end_matches('0').trim_end_matches('.').to_string()
        };
        let u = match self.unit.as_deref() {
            Some("mps") => "m/s".to_string(),
            Some("mps2") => "m/s2".to_string(),
            Some("kmh") => "km/h".to_string(),
            Some(s) => s.to_string(),
            None => format_dim(self.dim),
        };
        if u.is_empty() { num } else { format!("{} {}", num, u) }
    }
}

// ============================================================================
// 2. Tokens & Indentation-Aware Lexer
// ============================================================================

#[derive(Clone, Debug, PartialEq)]
enum TokKind {
    Int(i64),
    Float(f64),
    Str(String),
    FStr(Vec<(bool, String, Option<String>)>),
    Ident(String),
    Bool(bool),
    NoneLit,
    Newline,
    Indent,
    Dedent,
    Eof,
    LParen, RParen, LBracket, RBracket, LBrace, RBrace,
    Colon, Comma, Dot, At, Arrow, FatArrow, PlusMinus,
    Plus, Minus, Star, Slash, FloorDiv, Pow, Percent,
    Eq, PlusEq, MinusEq, StarEq, SlashEq,
    EqEq, Neq, Lt, Gt, Lte, Gte,
    And, Or, Not,
    Let, Const, Create, Variable, Constant, Update, Show, Fn, Return,
    Break, Continue, Try, Match, Import, As,
    If, Elif, Else, While, For, In,
    Require, Ensure, Budget, Mission, Send, Receive, Fail,
}

#[derive(Clone, Debug)]
struct Tok {
    kind: TokKind,
    line: usize,
}

fn read_fstring(chars: &[char], pos: &mut usize, line: &mut usize, quote: char) -> Result<TokKind, String> {
    let len = chars.len();
    *pos += 2; // skip f" or f'
    let mut parts: Vec<(bool, String, Option<String>)> = Vec::new();
    let mut lit = String::new();

    while *pos < len && chars[*pos] != quote {
        let ch = chars[*pos];
        if ch == '\\' && *pos + 1 < len {
            *pos += 1;
            match chars[*pos] {
                'n' => lit.push('\n'),
                't' => lit.push('\t'),
                'r' => lit.push('\r'),
                other => lit.push(other),
            }
            *pos += 1;
            continue;
        }
        if ch == '{' {
            if *pos + 1 < len && chars[*pos + 1] == '{' {
                lit.push('{');
                *pos += 2;
                continue;
            }
            if !lit.is_empty() {
                parts.push((false, lit.clone(), None));
                lit.clear();
            }
            *pos += 1; // skip '{'
            let mut expr_buf = String::new();
            let mut fmt_buf = String::new();
            let mut in_fmt = false;
            let mut brace_depth = 1usize;
            let mut bracket_depth = 0usize;
            let mut inner_quote: Option<char> = None;

            while *pos < len && brace_depth > 0 {
                let c = chars[*pos];
                if let Some(iq) = inner_quote {
                    let target = if in_fmt { &mut fmt_buf } else { &mut expr_buf };
                    if c == '\\' && *pos + 1 < len {
                        target.push(c);
                        *pos += 1;
                        target.push(chars[*pos]);
                        *pos += 1;
                        continue;
                    }
                    if c == iq { inner_quote = None; }
                    target.push(c);
                    *pos += 1;
                    continue;
                }
                if c == '"' || c == '\'' {
                    inner_quote = Some(c);
                    let target = if in_fmt { &mut fmt_buf } else { &mut expr_buf };
                    target.push(c);
                    *pos += 1;
                    continue;
                }
                if c == '{' {
                    brace_depth += 1;
                    let target = if in_fmt { &mut fmt_buf } else { &mut expr_buf };
                    target.push(c);
                    *pos += 1;
                    continue;
                }
                if c == '}' {
                    brace_depth -= 1;
                    *pos += 1;
                    if brace_depth == 0 { break; }
                    let target = if in_fmt { &mut fmt_buf } else { &mut expr_buf };
                    target.push(c);
                    continue;
                }
                if c == '[' || c == '(' { bracket_depth += 1; }
                else if c == ']' || c == ')' { bracket_depth = bracket_depth.saturating_sub(1); }
                else if c == ':' && !in_fmt && brace_depth == 1 && bracket_depth == 0 {
                    in_fmt = true;
                    *pos += 1;
                    continue;
                }
                if c == '\n' { *line += 1; }
                let target = if in_fmt { &mut fmt_buf } else { &mut expr_buf };
                target.push(c);
                *pos += 1;
            }
            if brace_depth > 0 {
                return Err(format!("PYR-ERR-0010|Line {}: unterminated f-string interpolation", *line));
            }
            let expr_trimmed = expr_buf.trim().to_string();
            if expr_trimmed.is_empty() {
                return Err(format!("PYR-ERR-0010|Line {}: empty interpolation '{{}}' in f-string", *line));
            }
            parts.push((true, expr_trimmed, if in_fmt { Some(fmt_buf) } else { None }));
            continue;
        }
        if ch == '}' {
            if *pos + 1 < len && chars[*pos + 1] == '}' {
                lit.push('}');
                *pos += 2;
                continue;
            }
            return Err(format!("PYR-ERR-0010|Line {}: single '}}' not allowed in f-string", *line));
        }
        if ch == '\n' { *line += 1; }
        lit.push(ch);
        *pos += 1;
    }
    if *pos >= len {
        return Err(format!("PYR-ERR-0010|Line {}: unterminated f-string", *line));
    }
    *pos += 1;
    if !lit.is_empty() {
        parts.push((false, lit, None));
    }
    Ok(TokKind::FStr(parts))
}

fn lex(source: &str) -> Result<Vec<Tok>, String> {
    let chars: Vec<char> = source.replace("\r\n", "\n").replace('\r', "\n").chars().collect();
    let len = chars.len();
    let mut pos = 0;
    let mut line = 1;
    let mut indent_stack: Vec<usize> = vec![0];
    let mut paren_depth: usize = 0;
    let mut at_start = true;
    let mut tokens: Vec<Tok> = Vec::new();

    while pos < len {
        if at_start && paren_depth == 0 {
            let mut spaces = 0;
            while pos < len && (chars[pos] == ' ' || chars[pos] == '\t') {
                spaces += if chars[pos] == '\t' { 4 } else { 1 };
                pos += 1;
            }
            if pos >= len { break; }
            if chars[pos] == '\n' { pos += 1; line += 1; continue; }
            if chars[pos] == '#' {
                while pos < len && chars[pos] != '\n' { pos += 1; }
                continue;
            }
            let cur = *indent_stack.last().unwrap();
            if spaces > cur {
                indent_stack.push(spaces);
                tokens.push(Tok { kind: TokKind::Indent, line });
            } else if spaces < cur {
                while spaces < *indent_stack.last().unwrap() {
                    indent_stack.pop();
                    tokens.push(Tok { kind: TokKind::Dedent, line });
                }
                if spaces != *indent_stack.last().unwrap() {
                    return Err(format!("PYR-ERR-0010|Line {}: inconsistent indentation", line));
                }
            }
            at_start = false;
        }
        if pos >= len { break; }
        let ch = chars[pos];
        if ch == ' ' || ch == '\t' { pos += 1; continue; }
        if ch == '#' {
            while pos < len && chars[pos] != '\n' { pos += 1; }
            continue;
        }
        if ch == '\n' {
            pos += 1;
            line += 1;
            if paren_depth == 0 {
                if let Some(last) = tokens.last() {
                    if !matches!(last.kind, TokKind::Newline | TokKind::Indent | TokKind::Dedent) {
                        tokens.push(Tok { kind: TokKind::Newline, line: line - 1 });
                    }
                }
                at_start = true;
            }
            continue;
        }
        if (ch == 'f' || ch == 'F') && pos + 1 < len && (chars[pos + 1] == '"' || chars[pos + 1] == '\'') {
            let quote = chars[pos + 1];
            let kind = read_fstring(&chars, &mut pos, &mut line, quote)?;
            tokens.push(Tok { kind, line });
            continue;
        }
        if ch.is_ascii_digit() {
            if ch == '0' && pos + 1 < len && matches!(chars[pos + 1], 'x' | 'X' | 'b' | 'B' | 'o' | 'O') {
                let base_ch = chars[pos + 1].to_ascii_lowercase();
                let radix = match base_ch { 'x' => 16, 'b' => 2, _ => 8 };
                pos += 2;
                let mut raw = String::new();
                while pos < len && (chars[pos].is_digit(radix) || chars[pos] == '_') {
                    if chars[pos] != '_' { raw.push(chars[pos]); }
                    pos += 1;
                }
                if raw.is_empty() {
                    return Err(format!("PYR-ERR-0010|Line {}: invalid integer literal", line));
                }
                let n = i64::from_str_radix(&raw, radix).map_err(|_| format!("PYR-ERR-0010|Line {}: bad int", line))?;
                tokens.push(Tok { kind: TokKind::Int(n), line });
                continue;
            }
            let mut raw = String::new();
            let mut is_float = false;
            while pos < len && (chars[pos].is_ascii_digit() || chars[pos] == '_' || (chars[pos] == '.' && !is_float && pos + 1 < len && chars[pos + 1].is_ascii_digit())) {
                if chars[pos] == '_' { pos += 1; continue; }
                if chars[pos] == '.' { is_float = true; }
                raw.push(chars[pos]);
                pos += 1;
            }
            if pos < len && (chars[pos] == 'e' || chars[pos] == 'E') {
                let has_exp = (pos + 1 < len && chars[pos + 1].is_ascii_digit())
                    || (pos + 2 < len && (chars[pos + 1] == '+' || chars[pos + 1] == '-') && chars[pos + 2].is_ascii_digit());
                if has_exp {
                    is_float = true;
                    raw.push(chars[pos]);
                    pos += 1;
                    if chars[pos] == '+' || chars[pos] == '-' {
                        raw.push(chars[pos]);
                        pos += 1;
                    }
                    while pos < len && (chars[pos].is_ascii_digit() || chars[pos] == '_') {
                        if chars[pos] != '_' { raw.push(chars[pos]); }
                        pos += 1;
                    }
                }
            }
            let kind = if is_float {
                TokKind::Float(raw.parse::<f64>().map_err(|_| format!("PYR-ERR-0010|Line {}: bad float", line))?)
            } else {
                TokKind::Int(raw.parse::<i64>().map_err(|_| format!("PYR-ERR-0010|Line {}: bad int", line))?)
            };
            tokens.push(Tok { kind, line });
            continue;
        }
        if ch == '"' || ch == '\'' {
            let q = ch;
            pos += 1;
            let mut s = String::new();
            while pos < len && chars[pos] != q {
                if chars[pos] == '\\' && pos + 1 < len {
                    pos += 1;
                    match chars[pos] {
                        'n' => s.push('\n'),
                        't' => s.push('\t'),
                        'r' => s.push('\r'),
                        other => s.push(other),
                    }
                } else {
                    if chars[pos] == '\n' { line += 1; }
                    s.push(chars[pos]);
                }
                pos += 1;
            }
            if pos >= len { return Err(format!("PYR-ERR-0010|Line {}: unterminated string", line)); }
            pos += 1;
            tokens.push(Tok { kind: TokKind::Str(s), line });
            continue;
        }
        if ch.is_ascii_alphabetic() || ch == '_' {
            let mut w = String::new();
            while pos < len && (chars[pos].is_ascii_alphanumeric() || chars[pos] == '_') {
                w.push(chars[pos]);
                pos += 1;
            }
            let kind = match w.as_str() {
                "let" => TokKind::Let, "const" => TokKind::Const,
                "create" => TokKind::Create, "variable" => TokKind::Variable,
                "constant" => TokKind::Constant, "update" => TokKind::Update,
                "show" => TokKind::Show, "fn" => TokKind::Fn,
                "return" => TokKind::Return, "break" => TokKind::Break, "continue" => TokKind::Continue,
                "try" => TokKind::Try, "match" => TokKind::Match, "import" => TokKind::Import, "as" => TokKind::As,
                "if" => TokKind::If, "elif" | "elseif" => TokKind::Elif,
                "else" => TokKind::Else, "while" => TokKind::While, "for" => TokKind::For,
                "in" => TokKind::In, "and" => TokKind::And, "or" => TokKind::Or, "not" => TokKind::Not,
                "true" => TokKind::Bool(true), "false" => TokKind::Bool(false), "none" => TokKind::NoneLit,
                "require" => TokKind::Require, "ensure" => TokKind::Ensure,
                "budget" => TokKind::Budget, "mission" => TokKind::Mission,
                "send" => TokKind::Send, "receive" => TokKind::Receive, "fail" => TokKind::Fail,
                _ => TokKind::Ident(w),
            };
            tokens.push(Tok { kind, line });
            continue;
        }
        if pos + 1 < len {
            let two: String = chars[pos..pos + 2].iter().collect();
            let matched = match two.as_str() {
                "->" => Some(TokKind::Arrow),
                "=>" => Some(TokKind::FatArrow),
                "==" => Some(TokKind::EqEq),
                "!=" => Some(TokKind::Neq),
                "<=" => Some(TokKind::Lte),
                ">=" => Some(TokKind::Gte),
                "+-" => Some(TokKind::PlusMinus),
                "**" => Some(TokKind::Pow),
                "//" => Some(TokKind::FloorDiv),
                "+=" => Some(TokKind::PlusEq),
                "-=" => Some(TokKind::MinusEq),
                "*=" => Some(TokKind::StarEq),
                "/=" => Some(TokKind::SlashEq),
                _ => None,
            };
            if let Some(k) = matched {
                tokens.push(Tok { kind: k, line });
                pos += 2;
                continue;
            }
        }
        let kind = match ch {
            '(' => { paren_depth += 1; TokKind::LParen }
            ')' => { paren_depth = paren_depth.saturating_sub(1); TokKind::RParen }
            '[' => { paren_depth += 1; TokKind::LBracket }
            ']' => { paren_depth = paren_depth.saturating_sub(1); TokKind::RBracket }
            '{' => { paren_depth += 1; TokKind::LBrace }
            '}' => { paren_depth = paren_depth.saturating_sub(1); TokKind::RBrace }
            ':' => TokKind::Colon, ',' => TokKind::Comma, '.' => TokKind::Dot, '@' => TokKind::At,
            '+' => TokKind::Plus, '-' => TokKind::Minus, '*' => TokKind::Star,
            '/' => TokKind::Slash, '%' => TokKind::Percent, '=' => TokKind::Eq,
            '<' => TokKind::Lt, '>' => TokKind::Gt,
            _ => return Err(format!("PYR-ERR-0010|Line {}: unexpected char '{}'", line, ch)),
        };
        tokens.push(Tok { kind, line });
        pos += 1;
    }
    if let Some(last) = tokens.last() {
        if !matches!(last.kind, TokKind::Newline | TokKind::Dedent) {
            tokens.push(Tok { kind: TokKind::Newline, line });
        }
    }
    while indent_stack.len() > 1 {
        indent_stack.pop();
        tokens.push(Tok { kind: TokKind::Dedent, line });
    }
    tokens.push(Tok { kind: TokKind::Eof, line });
    Ok(tokens)
}

// ============================================================================
// 3. AST
// ============================================================================

#[derive(Clone, Debug)]
enum Expr {
    Int(i64),
    Float(f64),
    Qty(f64, String),
    Str(String),
    FStr(Vec<(bool, Option<Box<Expr>>, Option<String>, String)>),
    Bool(bool),
    NoneVal,
    Ident(String),
    List(Vec<Expr>),
    Dict(Vec<(Expr, Expr)>),
    Unary(String, Box<Expr>),
    Binary(Box<Expr>, String, Box<Expr>),
    Uncertain(Box<Expr>, Box<Expr>),
    Call(Box<Expr>, Vec<Expr>, Vec<(String, Expr)>),
    Member(Box<Expr>, String),
    Index(Box<Expr>, Box<Expr>),
    Slice { target: Box<Expr>, start: Option<Box<Expr>>, stop: Option<Box<Expr>>, step: Option<Box<Expr>> },
    Receive(Box<Expr>),
    Lambda { params: Vec<String>, body: Box<Expr> },
}

#[derive(Clone, Debug)]
enum AssignTarget {
    Ident(String),
    Index(Box<Expr>, Box<Expr>),
    Member(Box<Expr>, String),
}

#[derive(Clone, Debug)]
struct StructFieldDef {
    name: String,
    default: Option<Expr>,
}

#[derive(Clone, Debug)]
#[allow(dead_code)]
enum Stmt {
    Let { name: String, val: Expr, is_const: bool },
    Assign { target: AssignTarget, val: Expr },
    CompoundAssign { target: AssignTarget, op: String, val: Expr },
    Expr(Expr),
    Return(Option<Expr>),
    Break,
    Continue,
    Fail(Expr),
    Require(Expr, Option<Expr>),
    Ensure(Expr, Option<Expr>),
    If { branches: Vec<(Expr, Vec<Stmt>)>, else_body: Option<Vec<Stmt>> },
    While { cond: Expr, body: Vec<Stmt> },
    For { var: String, iter: Expr, body: Vec<Stmt> },
    Match { subject: Expr, cases: Vec<(Option<Expr>, Vec<Stmt>)> },
    Try { try_body: Vec<Stmt>, catch_var: Option<String>, catch_body: Option<Vec<Stmt>>, finally_body: Option<Vec<Stmt>> },
    Fn { name: String, params: Vec<String>, body: Vec<Stmt> },
    StructDef { name: String, fields: Vec<StructFieldDef> },
    UsePkg { package: String, alias: Option<String> },
    ImportPath { path: String, alias: Option<String> },
    TestBlock,
    Budget { energy: Option<Expr>, steps: Option<Expr>, body: Vec<Stmt> },
    Mission { name: String, body: Vec<Stmt> },
    Send { payload: Expr, channel: Expr, priority: Option<Expr>, ttl: Option<Expr> },
}

// ============================================================================
// 4. Parser
// ============================================================================

struct Parser {
    toks: Vec<Tok>,
    pos: usize,
    depth: usize,
}

// Nesting cap for source and JSON, so hostile input returns an error instead
// of overflowing the native stack (which would abort the whole process).
const MAX_NESTING: usize = 200;

impl Parser {
    fn nested<T>(&mut self, parse: impl FnOnce(&mut Self) -> Result<T, String>) -> Result<T, String> {
        if self.depth >= MAX_NESTING {
            return Err(format!("PYR-ERR-0011|Line {}: nesting exceeds {} levels", self.cur().line, MAX_NESTING));
        }
        self.depth += 1;
        let out = parse(self);
        self.depth -= 1;
        out
    }
    fn cur(&self) -> &Tok { &self.toks[self.pos] }
    fn peek(&self, off: usize) -> &Tok {
        let i = (self.pos + off).min(self.toks.len() - 1);
        &self.toks[i]
    }
    fn adv(&mut self) -> Tok {
        let t = self.toks[self.pos].clone();
        if self.pos + 1 < self.toks.len() { self.pos += 1; }
        t
    }
    fn skip_nl(&mut self) {
        while matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
    }
    fn eat(&mut self, k: &TokKind) -> Result<Tok, String> {
        if &self.cur().kind == k { Ok(self.adv()) }
        else { Err(format!("PYR-ERR-0011|Line {}: expected {:?}, got {:?}", self.cur().line, k, self.cur().kind)) }
    }
    fn parse_program(&mut self) -> Result<Vec<Stmt>, String> {
        let mut out = Vec::new();
        self.skip_nl();
        while !matches!(self.cur().kind, TokKind::Eof) {
            out.push(self.parse_stmt()?);
            self.skip_nl();
        }
        Ok(out)
    }
    fn skip_type_ann(&mut self) -> Result<(), String> {
        match self.cur().kind {
            TokKind::Ident(_) => { self.adv(); }
            _ => return Err(format!("PYR-ERR-0011|Line {}: expected type annotation", self.cur().line)),
        }
        if matches!(self.cur().kind, TokKind::Slash) && matches!(self.peek(1).kind, TokKind::Ident(_)) {
            self.adv();
            self.adv();
        }
        Ok(())
    }
    fn parse_block(&mut self) -> Result<Vec<Stmt>, String> { self.nested(Self::parse_block_body) }
    fn parse_block_body(&mut self) -> Result<Vec<Stmt>, String> {
        if matches!(self.cur().kind, TokKind::Colon) { self.adv(); }
        self.eat(&TokKind::Newline)?;
        self.skip_nl();
        self.eat(&TokKind::Indent)?;
        let mut body = Vec::new();
        while !matches!(self.cur().kind, TokKind::Dedent | TokKind::Eof) {
            body.push(self.parse_stmt()?);
            self.skip_nl();
        }
        self.eat(&TokKind::Dedent)?;
        Ok(body)
    }
    fn expr_to_assign_target(e: Expr, line: usize) -> Result<AssignTarget, String> {
        match e {
            Expr::Ident(name) => Ok(AssignTarget::Ident(name)),
            Expr::Index(t, idx) => Ok(AssignTarget::Index(t, idx)),
            Expr::Member(t, m) => Ok(AssignTarget::Member(t, m)),
            _ => Err(format!("PYR-ERR-0011|Line {}: invalid assignment target", line)),
        }
    }
    fn parse_stmt(&mut self) -> Result<Stmt, String> {
        let line = self.cur().line;
        if matches!(self.cur().kind, TokKind::At) {
            while matches!(self.cur().kind, TokKind::At) {
                self.adv();
                match self.adv().kind {
                    TokKind::Ident(_) => {}
                    other => return Err(format!("PYR-ERR-0011|Line {}: expected decorator name, got {:?}", line, other)),
                }
                self.skip_nl();
            }
            if !matches!(self.cur().kind, TokKind::Fn) {
                return Err(format!("PYR-ERR-0011|Line {}: decorators only supported on 'fn'", line));
            }
        }
        match self.cur().kind.clone() {
            TokKind::Let | TokKind::Const => {
                let is_const = matches!(self.adv().kind, TokKind::Const);
                let name = match self.adv().kind { TokKind::Ident(s) => s, other => return Err(format!("Line {}: expected name, got {:?}", line, other)) };
                if matches!(self.cur().kind, TokKind::Colon) { self.adv(); self.skip_type_ann()?; }
                self.eat(&TokKind::Eq)?;
                let val = self.parse_expr()?;
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::Let { name, val, is_const })
            }
            TokKind::Create => {
                self.adv();
                let is_const = match self.adv().kind {
                    TokKind::Variable => false,
                    TokKind::Constant => true,
                    other => return Err(format!("Line {}: expected 'variable' or 'constant', got {:?}", line, other)),
                };
                let name = match self.adv().kind { TokKind::Ident(s) => s, other => return Err(format!("Line {}: expected name, got {:?}", line, other)) };
                if matches!(self.cur().kind, TokKind::Colon) { self.adv(); self.skip_type_ann()?; }
                self.eat(&TokKind::Eq)?;
                let val = self.parse_expr()?;
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::Let { name, val, is_const })
            }
            TokKind::Update => {
                self.adv();
                let lhs = self.parse_expr()?;
                let target = Self::expr_to_assign_target(lhs, line)?;
                if matches!(self.cur().kind, TokKind::PlusEq | TokKind::MinusEq | TokKind::StarEq | TokKind::SlashEq) {
                    let op = match self.adv().kind {
                        TokKind::PlusEq => "+", TokKind::MinusEq => "-", TokKind::StarEq => "*", _ => "/",
                    }.to_string();
                    let val = self.parse_expr()?;
                    if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                    return Ok(Stmt::CompoundAssign { target, op, val });
                }
                self.eat(&TokKind::Eq)?;
                let val = self.parse_expr()?;
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::Assign { target, val })
            }
            TokKind::Show => {
                self.adv();
                let mut args = vec![self.parse_expr()?];
                while matches!(self.cur().kind, TokKind::Comma) {
                    self.adv();
                    if matches!(self.cur().kind, TokKind::Newline | TokKind::Eof) { break; }
                    args.push(self.parse_expr()?);
                }
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::Expr(Expr::Call(Box::new(Expr::Ident("print".into())), args, Vec::new())))
            }
            TokKind::Fn => {
                self.adv();
                let name = match self.adv().kind { TokKind::Ident(s) => s, other => return Err(format!("Line {}: expected fn name, got {:?}", line, other)) };
                self.eat(&TokKind::LParen)?;
                let mut params = Vec::new();
                while !matches!(self.cur().kind, TokKind::RParen) {
                    let p = match self.adv().kind { TokKind::Ident(s) => s, other => return Err(format!("Line {}: expected param, got {:?}", line, other)) };
                    if matches!(self.cur().kind, TokKind::Colon) { self.adv(); self.skip_type_ann()?; }
                    params.push(p);
                    if matches!(self.cur().kind, TokKind::Comma) { self.adv(); } else { break; }
                }
                self.eat(&TokKind::RParen)?;
                if matches!(self.cur().kind, TokKind::Arrow) { self.adv(); self.skip_type_ann()?; }
                let body = self.parse_block()?;
                Ok(Stmt::Fn { name, params, body })
            }
            TokKind::Return => {
                self.adv();
                if matches!(self.cur().kind, TokKind::Newline | TokKind::Dedent | TokKind::Eof) {
                    if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                    Ok(Stmt::Return(None))
                } else {
                    let e = self.parse_expr()?;
                    if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                    Ok(Stmt::Return(Some(e)))
                }
            }
            TokKind::Break => {
                self.adv();
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::Break)
            }
            TokKind::Continue => {
                self.adv();
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::Continue)
            }
            TokKind::Fail => {
                self.adv();
                let e = self.parse_expr()?;
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::Fail(e))
            }
            TokKind::Require | TokKind::Ensure => {
                let is_req = matches!(self.adv().kind, TokKind::Require);
                let cond = self.parse_expr()?;
                let msg = if matches!(self.cur().kind, TokKind::Comma) { self.adv(); Some(self.parse_expr()?) } else { None };
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                if is_req { Ok(Stmt::Require(cond, msg)) } else { Ok(Stmt::Ensure(cond, msg)) }
            }
            TokKind::If => {
                self.adv();
                let cond = self.parse_expr()?;
                let body = self.parse_block()?;
                let mut branches = vec![(cond, body)];
                let mut else_body = None;
                loop {
                    if matches!(self.cur().kind, TokKind::Elif) {
                        self.adv();
                        let ec = self.parse_expr()?;
                        let eb = self.parse_block()?;
                        branches.push((ec, eb));
                    } else if matches!(self.cur().kind, TokKind::Else) && matches!(self.peek(1).kind, TokKind::If) {
                        self.adv(); // else
                        self.adv(); // if
                        let ec = self.parse_expr()?;
                        let eb = self.parse_block()?;
                        branches.push((ec, eb));
                    } else {
                        break;
                    }
                }
                if matches!(self.cur().kind, TokKind::Else) {
                    self.adv();
                    else_body = Some(self.parse_block()?);
                }
                Ok(Stmt::If { branches, else_body })
            }
            TokKind::While => {
                self.adv();
                let cond = self.parse_expr()?;
                let body = self.parse_block()?;
                Ok(Stmt::While { cond, body })
            }
            TokKind::For => {
                self.adv();
                let var = match self.adv().kind { TokKind::Ident(s) => s, other => return Err(format!("Line {}: expected var, got {:?}", line, other)) };
                self.eat(&TokKind::In)?;
                let iter = self.parse_expr()?;
                let body = self.parse_block()?;
                Ok(Stmt::For { var, iter, body })
            }
            TokKind::Match => {
                self.adv();
                let subject = self.parse_expr()?;
                self.eat(&TokKind::Colon)?;
                self.eat(&TokKind::Newline)?;
                self.skip_nl();
                self.eat(&TokKind::Indent)?;
                let mut cases = Vec::new();
                while !matches!(self.cur().kind, TokKind::Dedent | TokKind::Eof) {
                    let pattern = if matches!(&self.cur().kind, TokKind::Ident(s) if s == "_") {
                        self.adv();
                        None
                    } else {
                        Some(self.parse_expr()?)
                    };
                    self.eat(&TokKind::FatArrow)?;
                    let arm_body = if matches!(self.cur().kind, TokKind::Newline) {
                        self.adv();
                        self.skip_nl();
                        self.eat(&TokKind::Indent)?;
                        let mut b = Vec::new();
                        while !matches!(self.cur().kind, TokKind::Dedent | TokKind::Eof) {
                            b.push(self.parse_stmt()?);
                            self.skip_nl();
                        }
                        self.eat(&TokKind::Dedent)?;
                        b
                    } else {
                        vec![self.parse_stmt()?]
                    };
                    cases.push((pattern, arm_body));
                    self.skip_nl();
                }
                self.eat(&TokKind::Dedent)?;
                Ok(Stmt::Match { subject, cases })
            }
            TokKind::Try => {
                self.adv();
                let try_body = self.parse_block()?;
                self.skip_nl();
                let mut catch_var = None;
                let mut catch_body = None;
                let mut finally_body = None;
                if matches!(&self.cur().kind, TokKind::Ident(s) if s == "catch") {
                    self.adv();
                    if let TokKind::Ident(v) = self.cur().kind.clone() {
                        self.adv();
                        catch_var = Some(v);
                    }
                    catch_body = Some(self.parse_block()?);
                    self.skip_nl();
                }
                if matches!(&self.cur().kind, TokKind::Ident(s) if s == "finally") {
                    self.adv();
                    finally_body = Some(self.parse_block()?);
                }
                if catch_body.is_none() && finally_body.is_none() {
                    return Err(format!("PYR-ERR-0011|Line {}: expected 'catch' or 'finally' after 'try'", line));
                }
                Ok(Stmt::Try { try_body, catch_var, catch_body, finally_body })
            }
            TokKind::Import => {
                self.adv();
                let (is_pkg, target_str) = match self.adv().kind {
                    TokKind::Str(p) => (false, p),
                    TokKind::Ident(pkg) => (true, pkg),
                    other => return Err(format!("Line {}: expected import path or package, got {:?}", line, other)),
                };
                let alias = if matches!(self.cur().kind, TokKind::As) {
                    self.adv();
                    match self.adv().kind {
                        TokKind::Ident(a) => Some(a),
                        other => return Err(format!("Line {}: expected alias, got {:?}", line, other)),
                    }
                } else { None };
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                if is_pkg { Ok(Stmt::UsePkg { package: target_str, alias }) }
                else { Ok(Stmt::ImportPath { path: target_str, alias }) }
            }
            TokKind::Ident(ref s) if s == "struct" && matches!(self.peek(1).kind, TokKind::Ident(_)) => {
                self.adv();
                let name = match self.adv().kind { TokKind::Ident(n) => n, _ => unreachable!() };
                if matches!(self.cur().kind, TokKind::Colon) { self.adv(); }
                self.eat(&TokKind::Newline)?;
                self.skip_nl();
                self.eat(&TokKind::Indent)?;
                let mut fields = Vec::new();
                while !matches!(self.cur().kind, TokKind::Dedent | TokKind::Eof) {
                    let fname = match self.adv().kind { TokKind::Ident(n) => n, other => return Err(format!("Line {}: expected field name, got {:?}", line, other)) };
                    if matches!(self.cur().kind, TokKind::Colon) { self.adv(); self.skip_type_ann()?; }
                    let default = if matches!(self.cur().kind, TokKind::Eq) { self.adv(); Some(self.parse_expr()?) } else { None };
                    fields.push(StructFieldDef { name: fname, default });
                    if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                    self.skip_nl();
                }
                self.eat(&TokKind::Dedent)?;
                Ok(Stmt::StructDef { name, fields })
            }
            TokKind::Ident(ref s) if s == "use" && matches!(self.peek(1).kind, TokKind::Ident(_) | TokKind::Str(_)) => {
                self.adv();
                let pkg = match self.adv().kind {
                    TokKind::Str(p) => p,
                    TokKind::Ident(first) => {
                        let mut parts = vec![first];
                        while matches!(self.cur().kind, TokKind::Minus) && matches!(self.peek(1).kind, TokKind::Ident(_)) {
                            self.adv();
                            if let TokKind::Ident(p) = self.adv().kind { parts.push(p); }
                        }
                        parts.join("-")
                    }
                    _ => unreachable!(),
                };
                let alias = if matches!(self.cur().kind, TokKind::As) {
                    self.adv();
                    match self.adv().kind {
                        TokKind::Ident(a) => Some(a),
                        other => return Err(format!("Line {}: expected alias, got {:?}", line, other)),
                    }
                } else { None };
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::UsePkg { package: pkg, alias })
            }
            TokKind::Ident(ref s) if s == "test" && matches!(self.peek(1).kind, TokKind::Str(_)) => {
                self.adv();
                self.adv(); // test name
                let _body = self.parse_block()?;
                Ok(Stmt::TestBlock)
            }
            TokKind::Budget => {
                self.adv();
                let mut energy = None;
                let mut steps = None;
                while let TokKind::Ident(k) = self.cur().kind.clone() {
                    self.adv();
                    self.eat(&TokKind::Eq)?;
                    let v = self.parse_expr()?;
                    if k == "energy" { energy = Some(v); }
                    else if k == "steps" { steps = Some(v); }
                    if matches!(self.cur().kind, TokKind::Comma) { self.adv(); }
                }
                let body = self.parse_block()?;
                Ok(Stmt::Budget { energy, steps, body })
            }
            TokKind::Mission => {
                self.adv();
                let name = match self.adv().kind {
                    TokKind::Str(s) | TokKind::Ident(s) => s,
                    other => return Err(format!("Line {}: expected mission name, got {:?}", line, other)),
                };
                let body = self.parse_block()?;
                Ok(Stmt::Mission { name, body })
            }
            TokKind::Send => {
                self.adv();
                let payload = self.parse_expr()?;
                self.eat(&TokKind::Arrow)?;
                let channel = self.parse_expr()?;
                let mut priority = None;
                let mut ttl = None;
                while let TokKind::Ident(k) = self.cur().kind.clone() {
                    self.adv();
                    self.eat(&TokKind::Eq)?;
                    let v = self.parse_expr()?;
                    if k == "priority" { priority = Some(v); }
                    else if k == "ttl" { ttl = Some(v); }
                    if matches!(self.cur().kind, TokKind::Comma) { self.adv(); }
                }
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::Send { payload, channel, priority, ttl })
            }
            _ => {
                let expr = self.parse_expr()?;
                if matches!(self.cur().kind, TokKind::Eq) {
                    self.adv();
                    let val = self.parse_expr()?;
                    if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                    let target = Self::expr_to_assign_target(expr, line)?;
                    return Ok(Stmt::Assign { target, val });
                }
                if matches!(self.cur().kind, TokKind::PlusEq | TokKind::MinusEq | TokKind::StarEq | TokKind::SlashEq) {
                    let op = match self.adv().kind {
                        TokKind::PlusEq => "+", TokKind::MinusEq => "-", TokKind::StarEq => "*", _ => "/",
                    }.to_string();
                    let val = self.parse_expr()?;
                    if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                    let target = Self::expr_to_assign_target(expr, line)?;
                    return Ok(Stmt::CompoundAssign { target, op, val });
                }
                if matches!(self.cur().kind, TokKind::Newline) { self.adv(); }
                Ok(Stmt::Expr(expr))
            }
        }
    }
    fn parse_expr(&mut self) -> Result<Expr, String> { self.nested(Self::parse_or) }
    fn parse_or(&mut self) -> Result<Expr, String> {
        let mut l = self.parse_and()?;
        while matches!(self.cur().kind, TokKind::Or) { self.adv(); let r = self.parse_and()?; l = Expr::Binary(Box::new(l), "or".into(), Box::new(r)); }
        Ok(l)
    }
    fn parse_and(&mut self) -> Result<Expr, String> {
        let mut l = self.parse_not()?;
        while matches!(self.cur().kind, TokKind::And) { self.adv(); let r = self.parse_not()?; l = Expr::Binary(Box::new(l), "and".into(), Box::new(r)); }
        Ok(l)
    }
    fn parse_not(&mut self) -> Result<Expr, String> {
        if matches!(self.cur().kind, TokKind::Not) && !matches!(self.peek(1).kind, TokKind::In) {
            self.adv();
            return Ok(Expr::Unary("not".into(), Box::new(self.nested(Self::parse_not)?)));
        }
        self.parse_cmp()
    }
    fn parse_cmp(&mut self) -> Result<Expr, String> {
        let mut l = self.parse_add()?;
        loop {
            if matches!(self.cur().kind, TokKind::Not) && matches!(self.peek(1).kind, TokKind::In) {
                self.adv();
                self.adv();
                let r = self.parse_add()?;
                l = Expr::Binary(Box::new(l), "not in".into(), Box::new(r));
                continue;
            }
            let op = match self.cur().kind {
                TokKind::EqEq => "==", TokKind::Neq => "!=", TokKind::Lt => "<",
                TokKind::Gt => ">", TokKind::Lte => "<=", TokKind::Gte => ">=",
                TokKind::In => "in", _ => break,
            }.to_string();
            self.adv();
            let r = self.parse_add()?;
            l = Expr::Binary(Box::new(l), op, Box::new(r));
        }
        Ok(l)
    }
    fn parse_add(&mut self) -> Result<Expr, String> {
        let mut l = self.parse_mul()?;
        loop {
            let op = match self.cur().kind { TokKind::Plus => "+", TokKind::Minus => "-", _ => break }.to_string();
            self.adv();
            let r = self.parse_mul()?;
            l = Expr::Binary(Box::new(l), op, Box::new(r));
        }
        Ok(l)
    }
    fn parse_mul(&mut self) -> Result<Expr, String> {
        let mut l = self.parse_uncertain()?;
        loop {
            let op = match self.cur().kind {
                TokKind::Star => "*", TokKind::Slash => "/", TokKind::FloorDiv => "//", TokKind::Percent => "%",
                _ => break,
            }.to_string();
            self.adv();
            let r = self.parse_uncertain()?;
            l = Expr::Binary(Box::new(l), op, Box::new(r));
        }
        Ok(l)
    }
    fn parse_uncertain(&mut self) -> Result<Expr, String> {
        let l = self.parse_unary()?;
        if matches!(self.cur().kind, TokKind::PlusMinus) {
            self.adv();
            let r = self.parse_unary()?;
            return Ok(Expr::Uncertain(Box::new(l), Box::new(r)));
        }
        Ok(l)
    }
    fn parse_unary(&mut self) -> Result<Expr, String> {
        if matches!(self.cur().kind, TokKind::Minus) {
            self.adv();
            // -10 degC is the reading -10 degC, not -(10 degC): negating after
            // conversion would corrupt offset units. `**` still binds tighter.
            // Mirrors Parser.parse_unary in mirapgl/parser.py.
            if matches!(self.cur().kind, TokKind::Int(_) | TokKind::Float(_)) {
                let start = self.pos;
                if let Expr::Qty(v, u) = self.parse_primary()? {
                    let expr = self.parse_postfix_from(Expr::Qty(-v, u))?;
                    if !matches!(self.cur().kind, TokKind::Pow) { return Ok(expr); }
                }
                self.pos = start;
            }
            return Ok(Expr::Unary("-".into(), Box::new(self.nested(Self::parse_unary)?)));
        }
        if matches!(self.cur().kind, TokKind::Plus) { self.adv(); return self.nested(Self::parse_unary); }
        self.parse_power()
    }
    fn parse_power(&mut self) -> Result<Expr, String> {
        let l = self.parse_postfix()?;
        if matches!(self.cur().kind, TokKind::Pow) {
            self.adv();
            let r = self.nested(Self::parse_unary)?;
            return Ok(Expr::Binary(Box::new(l), "**".into(), Box::new(r)));
        }
        Ok(l)
    }
    fn parse_postfix(&mut self) -> Result<Expr, String> {
        let e = self.parse_primary()?;
        self.parse_postfix_from(e)
    }
    fn parse_postfix_from(&mut self, mut e: Expr) -> Result<Expr, String> {
        loop {
            if matches!(self.cur().kind, TokKind::LParen) {
                self.adv();
                let mut args = Vec::new();
                let mut kwargs = Vec::new();
                while !matches!(self.cur().kind, TokKind::RParen) {
                    if let TokKind::Ident(k) = self.cur().kind.clone() {
                        if matches!(self.peek(1).kind, TokKind::Eq) {
                            self.adv();
                            self.adv();
                            kwargs.push((k, self.parse_expr()?));
                            if matches!(self.cur().kind, TokKind::Comma) { self.adv(); } else { break; }
                            continue;
                        }
                    }
                    args.push(self.parse_expr()?);
                    if matches!(self.cur().kind, TokKind::Comma) { self.adv(); } else { break; }
                }
                self.eat(&TokKind::RParen)?;
                e = Expr::Call(Box::new(e), args, kwargs);
            } else if matches!(self.cur().kind, TokKind::Dot) {
                self.adv();
                let m = match self.adv().kind { TokKind::Ident(s) => s, other => return Err(format!("Expected member, got {:?}", other)) };
                e = Expr::Member(Box::new(e), m);
            } else if matches!(self.cur().kind, TokKind::LBracket) {
                self.adv();
                if matches!(self.cur().kind, TokKind::Colon) {
                    self.adv();
                    let stop = if !matches!(self.cur().kind, TokKind::Colon | TokKind::RBracket) {
                        Some(Box::new(self.parse_expr()?))
                    } else { None };
                    let step = if matches!(self.cur().kind, TokKind::Colon) {
                        self.adv();
                        if !matches!(self.cur().kind, TokKind::RBracket) { Some(Box::new(self.parse_expr()?)) } else { None }
                    } else { None };
                    self.eat(&TokKind::RBracket)?;
                    e = Expr::Slice { target: Box::new(e), start: None, stop, step };
                } else {
                    let first = self.parse_expr()?;
                    if matches!(self.cur().kind, TokKind::Colon) {
                        self.adv();
                        let stop = if !matches!(self.cur().kind, TokKind::Colon | TokKind::RBracket) {
                            Some(Box::new(self.parse_expr()?))
                        } else { None };
                        let step = if matches!(self.cur().kind, TokKind::Colon) {
                            self.adv();
                            if !matches!(self.cur().kind, TokKind::RBracket) { Some(Box::new(self.parse_expr()?)) } else { None }
                        } else { None };
                        self.eat(&TokKind::RBracket)?;
                        e = Expr::Slice { target: Box::new(e), start: Some(Box::new(first)), stop, step };
                    } else {
                        self.eat(&TokKind::RBracket)?;
                        e = Expr::Index(Box::new(e), Box::new(first));
                    }
                }
            } else {
                break;
            }
        }
        Ok(e)
    }
    fn is_arrow_lambda(&self) -> bool {
        if !matches!(self.cur().kind, TokKind::LParen) { return false; }
        let mut idx = self.pos + 1;
        let n = self.toks.len();
        if idx >= n { return false; }
        if matches!(self.toks[idx].kind, TokKind::RParen) {
            return idx + 1 < n && matches!(self.toks[idx + 1].kind, TokKind::FatArrow);
        }
        while idx < n {
            if !matches!(self.toks[idx].kind, TokKind::Ident(_)) { return false; }
            idx += 1;
            if idx >= n { return false; }
            if matches!(self.toks[idx].kind, TokKind::Comma) {
                idx += 1;
                if idx < n && matches!(self.toks[idx].kind, TokKind::RParen) {
                    return idx + 1 < n && matches!(self.toks[idx + 1].kind, TokKind::FatArrow);
                }
                continue;
            }
            if matches!(self.toks[idx].kind, TokKind::RParen) {
                return idx + 1 < n && matches!(self.toks[idx + 1].kind, TokKind::FatArrow);
            }
            return false;
        }
        false
    }
    fn parse_primary(&mut self) -> Result<Expr, String> {
        let tok = self.cur().clone();
        match tok.kind {
            TokKind::Int(n) => {
                self.adv();
                if let Some(u) = self.try_unit() { Ok(Expr::Qty(n as f64, u)) } else { Ok(Expr::Int(n)) }
            }
            TokKind::Float(f) => {
                self.adv();
                if let Some(u) = self.try_unit() { Ok(Expr::Qty(f, u)) } else { Ok(Expr::Float(f)) }
            }
            TokKind::Str(s) => { self.adv(); Ok(Expr::Str(s)) }
            TokKind::FStr(parts) => {
                self.adv();
                let mut parsed = Vec::new();
                for (is_expr, text, fmt_spec) in parts {
                    if !is_expr {
                        parsed.push((false, None, None, text));
                    } else {
                        let sub_toks = lex(&text)?;
                        let mut sub_p = Parser { toks: sub_toks, pos: 0, depth: self.depth + 1 };
                        let e = sub_p.parse_expr()?;
                        parsed.push((true, Some(Box::new(e)), fmt_spec, text));
                    }
                }
                Ok(Expr::FStr(parsed))
            }
            TokKind::Bool(b) => { self.adv(); Ok(Expr::Bool(b)) }
            TokKind::NoneLit => { self.adv(); Ok(Expr::NoneVal) }
            TokKind::Ident(s) => { self.adv(); Ok(Expr::Ident(s)) }
            TokKind::Receive => { self.adv(); Ok(Expr::Receive(Box::new(self.parse_primary()?))) }
            TokKind::Fn => {
                self.adv();
                self.eat(&TokKind::LParen)?;
                let mut params = Vec::new();
                while !matches!(self.cur().kind, TokKind::RParen) {
                    let p = match self.adv().kind { TokKind::Ident(s) => s, other => return Err(format!("Line {}: expected lambda param, got {:?}", tok.line, other)) };
                    if matches!(self.cur().kind, TokKind::Colon) { self.adv(); self.skip_type_ann()?; }
                    params.push(p);
                    if matches!(self.cur().kind, TokKind::Comma) { self.adv(); } else { break; }
                }
                self.eat(&TokKind::RParen)?;
                if matches!(self.cur().kind, TokKind::Arrow) { self.adv(); self.skip_type_ann()?; }
                self.eat(&TokKind::Colon)?;
                let body = self.parse_expr()?;
                Ok(Expr::Lambda { params, body: Box::new(body) })
            }
            TokKind::LParen => {
                if self.is_arrow_lambda() {
                    self.adv();
                    let mut params = Vec::new();
                    while !matches!(self.cur().kind, TokKind::RParen) {
                        if let TokKind::Ident(p) = self.adv().kind { params.push(p); }
                        if matches!(self.cur().kind, TokKind::Comma) { self.adv(); } else { break; }
                    }
                    self.eat(&TokKind::RParen)?;
                    self.eat(&TokKind::FatArrow)?;
                    let body = self.parse_expr()?;
                    return Ok(Expr::Lambda { params, body: Box::new(body) });
                }
                self.adv();
                let e = self.parse_expr()?;
                self.eat(&TokKind::RParen)?;
                Ok(e)
            }
            TokKind::LBracket => {
                self.adv();
                let mut els = Vec::new();
                while !matches!(self.cur().kind, TokKind::RBracket) {
                    els.push(self.parse_expr()?);
                    if matches!(self.cur().kind, TokKind::Comma) { self.adv(); } else { break; }
                }
                self.eat(&TokKind::RBracket)?;
                Ok(Expr::List(els))
            }
            TokKind::LBrace => {
                self.adv();
                let mut pairs = Vec::new();
                while !matches!(self.cur().kind, TokKind::RBrace) {
                    let k = self.parse_expr()?;
                    self.eat(&TokKind::Colon)?;
                    let v = self.parse_expr()?;
                    pairs.push((k, v));
                    if matches!(self.cur().kind, TokKind::Comma) { self.adv(); } else { break; }
                }
                self.eat(&TokKind::RBrace)?;
                Ok(Expr::Dict(pairs))
            }
            other => Err(format!("PYR-ERR-0011|Line {}: unexpected token {:?}", tok.line, other)),
        }
    }
    fn try_unit(&mut self) -> Option<String> {
        if let TokKind::Ident(u) = self.cur().kind.clone() {
            if u == "m" && matches!(self.peek(1).kind, TokKind::Slash) {
                if let TokKind::Ident(d) = &self.peek(2).kind {
                    if d == "s" { self.adv(); self.adv(); self.adv(); return Some("mps".into()); }
                    if d == "s2" { self.adv(); self.adv(); self.adv(); return Some("mps2".into()); }
                }
            }
            if u == "km" && matches!(self.peek(1).kind, TokKind::Slash) {
                if let TokKind::Ident(d) = &self.peek(2).kind {
                    if d == "h" { self.adv(); self.adv(); self.adv(); return Some("kmh".into()); }
                }
            }
            if is_unit(&u) { self.adv(); return Some(u); }
        }
        None
    }
}

// ============================================================================
// 5. Runtime Values, TMR, Uncertainty, JSON/CSV, DTN & Evaluator (Zero GC)
// ============================================================================

#[derive(Clone, Debug)]
struct TmrVal {
    replicas: [Box<Val>; 3],
    healed: u64,
}

impl TmrVal {
    fn new(v: Val) -> Self {
        Self { replicas: [Box::new(v.clone()), Box::new(v.clone()), Box::new(v)], healed: 0 }
    }
    fn scrub(&mut self) -> Result<Val, String> {
        let eq01 = vals_eq(&self.replicas[0], &self.replicas[1]);
        let eq12 = vals_eq(&self.replicas[1], &self.replicas[2]);
        let eq02 = vals_eq(&self.replicas[0], &self.replicas[2]);
        if eq01 && eq12 { return Ok((*self.replicas[0]).clone()); }
        if eq01 { self.replicas[2] = self.replicas[0].clone(); self.healed += 1; return Ok((*self.replicas[0]).clone()); }
        if eq02 { self.replicas[1] = self.replicas[0].clone(); self.healed += 1; return Ok((*self.replicas[0]).clone()); }
        if eq12 { self.replicas[0] = self.replicas[1].clone(); self.healed += 1; return Ok((*self.replicas[1]).clone()); }
        Err("PYR-ERR-0014|RadiationError: unrecoverable TMR double-fault".into())
    }
}

#[derive(Clone, Debug)]
enum Val {
    Int(i64),
    Float(f64),
    Qty(Quantity),
    Str(String),
    Bool(bool),
    NoneVal,
    List(Vec<Val>),
    Dict(HashMap<String, Val>),
    Uncertain(Box<Val>, Box<Val>),
    /// ok(value) / err(error) business outcome.
    Outcome { ok: bool, payload: Box<Val> },
    Tmr(usize),
    Fn { params: Vec<String>, body: Vec<Stmt>, closure: usize },
    Lambda { params: Vec<String>, body: Box<Expr>, closure: usize },
    NativeFn(String),
    StructDef { name: String, fields: Vec<(String, Option<Val>)> },
    StructInst { name: String, fields: HashMap<String, Val> },
    ErrorVal { message: String, code: String, category: String, line: i64 },
}

impl Val {
    fn as_f64(&self) -> Result<f64, String> {
        match self {
            Val::Int(n) => Ok(*n as f64),
            Val::Float(f) => Ok(*f),
            Val::Qty(q) => Ok(q.number()),
            _ => Err(format!("PYR-ERR-0017|MyraTypeError: expected number, got {}", self.display())),
        }
    }
    fn as_si_or_f64(&self) -> Result<f64, String> {
        match self {
            Val::Int(n) => Ok(*n as f64),
            Val::Float(f) => Ok(*f),
            Val::Qty(q) => Ok(q.si),
            _ => Err(format!("PYR-ERR-0017|MyraTypeError: expected number or Quantity, got {}", self.display())),
        }
    }
    fn truthy(&self) -> bool {
        match self {
            Val::Bool(b) => *b,
            Val::NoneVal => false,
            Val::Int(n) => *n != 0,
            Val::Float(f) => *f != 0.0,
            Val::Str(s) => !s.is_empty(),
            Val::List(l) => !l.is_empty(),
            Val::Dict(d) => !d.is_empty(),
            _ => true,
        }
    }
    fn display(&self) -> String {
        match self {
            Val::Int(n) => n.to_string(),
            Val::Float(f) => {
                if (f - f.round()).abs() < 1e-9 && f.abs() < 1e9 { format!("{:.1}", f) } else { format!("{}", f) }
            }
            Val::Qty(q) => q.display(),
            Val::Str(s) => s.clone(),
            Val::Bool(b) => if *b { "true" } else { "false" }.to_string(),
            Val::NoneVal => "none".to_string(),
            Val::List(l) => format!("[{}]", l.iter().map(|x| x.display()).collect::<Vec<_>>().join(", ")),
            Val::Dict(d) => {
                let mut keys: Vec<&String> = d.keys().collect();
                keys.sort();
                format!("{{{}}}", keys.into_iter().map(|k| format!("\"{}\": {}", k, d[k].display())).collect::<Vec<_>>().join(", "))
            }
            Val::Uncertain(v, t) => format!("{} +- {}", v.display(), t.display()),
            Val::Tmr(id) => format!("TMR#{}", id),
            Val::Fn { .. } | Val::Lambda { .. } | Val::NativeFn(_) => "<fn>".to_string(),
            Val::StructDef { name, .. } => format!("<struct {}>", name),
            Val::StructInst { name, fields } => {
                let mut keys: Vec<&String> = fields.keys().collect();
                keys.sort();
                let inner = keys.into_iter().map(|k| format!("{}={}", k, fields[k].display())).collect::<Vec<_>>().join(", ");
                format!("{}({})", name, inner)
            }
            Val::ErrorVal { message, .. } => message.clone(),
            Val::Outcome { ok, payload } => {
                let inner = match &**payload {
                    Val::Str(s) => format!("'{}'", s),
                    other => other.display(),
                };
                format!("{}({})", if *ok { "ok" } else { "err" }, inner)
            }
        }
    }
}

pub fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn val_to_json(v: &Val) -> String {
    match v {
        Val::NoneVal => "null".to_string(),
        Val::Bool(b) => if *b { "true" } else { "false" }.to_string(),
        Val::Int(n) => n.to_string(),
        Val::Float(f) => format!("{}", f),
        Val::Str(s) => json_escape(s),
        Val::Qty(q) => json_escape(&q.display()),
        Val::List(items) => format!("[{}]", items.iter().map(val_to_json).collect::<Vec<_>>().join(", ")),
        Val::Dict(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let pairs: Vec<String> = keys.into_iter().map(|k| format!("{}: {}", json_escape(k), val_to_json(&map[k]))).collect();
            format!("{{{}}}", pairs.join(", "))
        }
        Val::Outcome { ok, payload } => format!(
            "{{\"ok\": {}, \"{}\": {}}}",
            ok, if *ok { "value" } else { "error" }, val_to_json(payload)
        ),
        other => json_escape(&other.display()),
    }
}

struct JsonParser<'a> {
    chars: &'a [u8],
    pos: usize,
    depth: usize,
}

impl<'a> JsonParser<'a> {
    fn skip_ws(&mut self) {
        while self.pos < self.chars.len() && matches!(self.chars[self.pos], b' ' | b'\t' | b'\n' | b'\r') {
            self.pos += 1;
        }
    }
    fn parse_val(&mut self) -> Result<Val, String> {
        if self.depth >= MAX_NESTING { return Err("PYR-ERR-0017|json_decode: nesting too deep".into()); }
        self.depth += 1;
        let out = self.parse_val_inner();
        self.depth -= 1;
        out
    }
    fn parse_val_inner(&mut self) -> Result<Val, String> {
        self.skip_ws();
        if self.pos >= self.chars.len() { return Err("PYR-ERR-0017|json_decode: unexpected EOF".into()); }
        match self.chars[self.pos] {
            b'n' => {
                if self.chars[self.pos..].starts_with(b"null") { self.pos += 4; Ok(Val::NoneVal) }
                else { Err("PYR-ERR-0017|json_decode: invalid literal".into()) }
            }
            b't' => {
                if self.chars[self.pos..].starts_with(b"true") { self.pos += 4; Ok(Val::Bool(true)) }
                else { Err("PYR-ERR-0017|json_decode: invalid literal".into()) }
            }
            b'f' => {
                if self.chars[self.pos..].starts_with(b"false") { self.pos += 5; Ok(Val::Bool(false)) }
                else { Err("PYR-ERR-0017|json_decode: invalid literal".into()) }
            }
            b'"' => Ok(Val::Str(self.parse_str()?)),
            b'[' => {
                self.pos += 1;
                let mut out = Vec::new();
                self.skip_ws();
                if self.pos < self.chars.len() && self.chars[self.pos] == b']' { self.pos += 1; return Ok(Val::List(out)); }
                loop {
                    out.push(self.parse_val()?);
                    self.skip_ws();
                    if self.pos < self.chars.len() && self.chars[self.pos] == b',' { self.pos += 1; continue; }
                    if self.pos < self.chars.len() && self.chars[self.pos] == b']' { self.pos += 1; break; }
                    return Err("PYR-ERR-0017|json_decode: expected ',' or ']'".into());
                }
                Ok(Val::List(out))
            }
            b'{' => {
                self.pos += 1;
                let mut map = HashMap::new();
                self.skip_ws();
                if self.pos < self.chars.len() && self.chars[self.pos] == b'}' { self.pos += 1; return Ok(Val::Dict(map)); }
                loop {
                    self.skip_ws();
                    let k = self.parse_str()?;
                    self.skip_ws();
                    if self.pos >= self.chars.len() || self.chars[self.pos] != b':' {
                        return Err("PYR-ERR-0017|json_decode: expected ':'".into());
                    }
                    self.pos += 1;
                    let v = self.parse_val()?;
                    map.insert(k, v);
                    self.skip_ws();
                    if self.pos < self.chars.len() && self.chars[self.pos] == b',' { self.pos += 1; continue; }
                    if self.pos < self.chars.len() && self.chars[self.pos] == b'}' { self.pos += 1; break; }
                    return Err("PYR-ERR-0017|json_decode: expected ',' or '}'".into());
                }
                Ok(Val::Dict(map))
            }
            b'-' | b'0'..=b'9' => {
                let start = self.pos;
                if self.chars[self.pos] == b'-' { self.pos += 1; }
                let mut is_float = false;
                while self.pos < self.chars.len() && matches!(self.chars[self.pos], b'0'..=b'9' | b'.' | b'e' | b'E' | b'+' | b'-') {
                    if self.chars[self.pos] == b'.' || self.chars[self.pos] == b'e' || self.chars[self.pos] == b'E' {
                        is_float = true;
                    }
                    if (self.chars[self.pos] == b'+' || self.chars[self.pos] == b'-') && self.pos > start && !matches!(self.chars[self.pos - 1], b'e' | b'E') {
                        break;
                    }
                    self.pos += 1;
                }
                let raw = std::str::from_utf8(&self.chars[start..self.pos]).map_err(|_| "PYR-ERR-0017|json_decode: bad utf8".to_string())?;
                if is_float {
                    raw.parse::<f64>().map(Val::Float).map_err(|_| "PYR-ERR-0017|json_decode: invalid float".into())
                } else {
                    raw.parse::<i64>().map(Val::Int).map_err(|_| "PYR-ERR-0017|json_decode: invalid int".into())
                }
            }
            _ => Err("PYR-ERR-0017|json_decode: unexpected character".into()),
        }
    }
    fn parse_str(&mut self) -> Result<String, String> {
        if self.pos >= self.chars.len() || self.chars[self.pos] != b'"' {
            return Err("PYR-ERR-0017|json_decode: expected string".into());
        }
        self.pos += 1;
        let mut out: Vec<u8> = Vec::new();
        while let Some(&byte) = self.chars.get(self.pos) {
            self.pos += 1;
            match byte {
                b'"' => return String::from_utf8(out).map_err(|_| "PYR-ERR-0017|json_decode: bad utf8".into()),
                b'\\' => {
                    let esc = *self.chars.get(self.pos).ok_or("PYR-ERR-0017|json_decode: unterminated escape")?;
                    self.pos += 1;
                    let ch = match esc {
                        b'"' => '"',
                        b'\\' => '\\',
                        b'/' => '/',
                        b'b' => '\u{8}',
                        b'f' => '\u{c}',
                        b'n' => '\n',
                        b'r' => '\r',
                        b't' => '\t',
                        b'u' => self.parse_unicode_escape()?,
                        _ => return Err("PYR-ERR-0017|json_decode: invalid escape".into()),
                    };
                    out.extend_from_slice(ch.encode_utf8(&mut [0u8; 4]).as_bytes());
                }
                b if b < 0x20 => return Err("PYR-ERR-0017|json_decode: control character in string".into()),
                b => out.push(b),
            }
        }
        Err("PYR-ERR-0017|json_decode: unterminated string".into())
    }
    fn parse_hex4(&mut self) -> Result<u32, String> {
        let err = || "PYR-ERR-0017|json_decode: invalid \\u escape".to_string();
        let digits = self.chars.get(self.pos..self.pos + 4).ok_or_else(err)?;
        if !digits.iter().all(u8::is_ascii_hexdigit) { return Err(err()); }
        self.pos += 4;
        std::str::from_utf8(digits).ok().and_then(|h| u32::from_str_radix(h, 16).ok()).ok_or_else(err)
    }
    fn parse_unicode_escape(&mut self) -> Result<char, String> {
        let hi = self.parse_hex4()?;
        let code = if (0xD800..0xDC00).contains(&hi) && self.chars[self.pos..].starts_with(b"\\u") {
            self.pos += 2;
            let lo = self.parse_hex4()?;
            if !(0xDC00..0xE000).contains(&lo) { return Err("PYR-ERR-0017|json_decode: invalid surrogate pair".into()); }
            0x10000 + ((hi - 0xD800) << 10) + (lo - 0xDC00)
        } else { hi };
        char::from_u32(code).ok_or_else(|| "PYR-ERR-0017|json_decode: lone surrogate".into())
    }
}

fn json_decode(s: &str) -> Result<Val, String> {
    let mut p = JsonParser { chars: s.as_bytes(), pos: 0, depth: 0 };
    let v = p.parse_val()?;
    p.skip_ws();
    if p.pos < p.chars.len() {
        return Err("PYR-ERR-0017|json_decode: trailing characters".into());
    }
    Ok(v)
}

fn csv_parse(text: &str) -> Val {
    let mut rows = Vec::new();
    let norm = text.replace("\r\n", "\n");
    for line in norm.lines() {
        let mut row = Vec::new();
        let mut cur = String::new();
        let mut in_quotes = false;
        let chars: Vec<char> = line.chars().collect();
        let mut i = 0;
        while i < chars.len() {
            let c = chars[i];
            if in_quotes {
                if c == '"' {
                    if i + 1 < chars.len() && chars[i + 1] == '"' {
                        cur.push('"');
                        i += 2;
                        continue;
                    }
                    in_quotes = false;
                } else {
                    cur.push(c);
                }
            } else if c == '"' {
                in_quotes = true;
            } else if c == ',' {
                row.push(Val::Str(cur.clone()));
                cur.clear();
            } else {
                cur.push(c);
            }
            i += 1;
        }
        row.push(Val::Str(cur));
        rows.push(Val::List(row));
    }
    Val::List(rows)
}

// Pure-Rust FIPS 180-4 SHA-256 & RFC 2104 HMAC-SHA256 (zero external crates)
fn sha256_raw(input: &[u8]) -> [u8; 32] {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    let mut msg = input.to_vec();
    let bit_len = (msg.len() as u64) * 8;
    msg.push(0x80);
    while (msg.len() % 64) != 56 { msg.push(0); }
    msg.extend_from_slice(&bit_len.to_be_bytes());

    for chunk in msg.chunks(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([chunk[4 * i], chunk[4 * i + 1], chunk[4 * i + 2], chunk[4 * i + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh] = h;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = hh.wrapping_add(s1).wrapping_add(ch).wrapping_add(K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);
            hh = g; g = f; f = e; e = d.wrapping_add(temp1);
            d = c; c = b; b = a; a = temp1.wrapping_add(temp2);
        }
        h[0] = h[0].wrapping_add(a); h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c); h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e); h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g); h[7] = h[7].wrapping_add(hh);
    }
    let mut out = [0u8; 32];
    for (i, word) in h.iter().enumerate() {
        out[4 * i..4 * i + 4].copy_from_slice(&word.to_be_bytes());
    }
    out
}

fn sha256_hex(input: &[u8]) -> String {
    let digest = sha256_raw(input);
    let mut out = String::with_capacity(64);
    for b in &digest { out.push_str(&format!("{:02x}", b)); }
    out
}

fn hmac_sha256_hex(key: &[u8], msg: &[u8]) -> String {
    let mut k_block = [0u8; 64];
    if key.len() > 64 {
        let kh = sha256_raw(key);
        k_block[..32].copy_from_slice(&kh);
    } else {
        k_block[..key.len()].copy_from_slice(key);
    }
    let mut ipad = Vec::with_capacity(64 + msg.len());
    let mut opad = Vec::with_capacity(64 + 32);
    for &b in &k_block {
        ipad.push(b ^ 0x36);
        opad.push(b ^ 0x5c);
    }
    ipad.extend_from_slice(msg);
    let inner = sha256_raw(&ipad);
    opad.extend_from_slice(&inner);
    sha256_hex(&opad)
}

fn const_time_eq(a: &str, b: &str) -> bool {
    let ab = a.as_bytes();
    let bb = b.as_bytes();
    if ab.len() != bb.len() { return false; }
    let mut diff = 0u8;
    for (&x, &y) in ab.iter().zip(bb.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

fn vals_eq(a: &Val, b: &Val) -> bool {
    match (a, b) {
        (Val::Int(x), Val::Int(y)) => x == y,
        (Val::Float(x), Val::Float(y)) => (x - y).abs() < 1e-9,
        (Val::Int(x), Val::Float(y)) => (*x as f64 - y).abs() < 1e-9,
        (Val::Float(x), Val::Int(y)) => (x - *y as f64).abs() < 1e-9,
        (Val::Qty(x), Val::Qty(y)) => x.dim == y.dim && (x.si - y.si).abs() <= 1e-9 * x.si.abs().max(y.si.abs()).max(1.0),
        (Val::Uncertain(av, at), Val::Uncertain(bv, bt)) => vals_eq(av, bv) && vals_eq(at, bt),
        (Val::Str(x), Val::Str(y)) => x == y,
        (Val::Bool(x), Val::Bool(y)) => x == y,
        (Val::NoneVal, Val::NoneVal) => true,
        (Val::Outcome { ok: a, payload: x }, Val::Outcome { ok: b, payload: y }) => a == b && vals_eq(x, y),
        (Val::List(xs), Val::List(ys)) => xs.len() == ys.len() && xs.iter().zip(ys.iter()).all(|(x, y)| vals_eq(x, y)),
        _ => false,
    }
}

fn vals_cmp(a: &Val, b: &Val) -> Result<Ordering, String> {
    match (a, b) {
        (Val::Int(x), Val::Int(y)) => Ok(x.cmp(y)),
        (Val::Float(x), Val::Float(y)) => x.partial_cmp(y).ok_or_else(|| "PYR-ERR-0015|MathError: cannot compare NaN".to_string()),
        (Val::Int(x), Val::Float(y)) => (*x as f64).partial_cmp(y).ok_or_else(|| "PYR-ERR-0015|MathError: cannot compare NaN".to_string()),
        (Val::Float(x), Val::Int(y)) => x.partial_cmp(&(*y as f64)).ok_or_else(|| "PYR-ERR-0015|MathError: cannot compare NaN".to_string()),
        (Val::Qty(x), Val::Qty(y)) => {
            if x.dim != y.dim {
                return Err(format!("PYR-ERR-0001|UnitError: cannot compare [{}] with [{}]", format_dim(x.dim), format_dim(y.dim)));
            }
            x.si.partial_cmp(&y.si).ok_or_else(|| "PYR-ERR-0015|MathError: cannot compare NaN".to_string())
        }
        (Val::Str(x), Val::Str(y)) => Ok(x.cmp(y)),
        (Val::Bool(x), Val::Bool(y)) => Ok(x.cmp(y)),
        (Val::List(xs), Val::List(ys)) => {
            for (x, y) in xs.iter().zip(ys.iter()) {
                let ord = vals_cmp(x, y)?;
                if ord != Ordering::Equal {
                    return Ok(ord);
                }
            }
            Ok(xs.len().cmp(&ys.len()))
        }
        _ => Err(format!("PYR-ERR-0017|MyraTypeError: cannot compare {} and {}", a.display(), b.display())),
    }
}

fn iter_to_vec(v: &Val, fn_name: &str) -> Result<Vec<Val>, String> {
    match v {
        Val::List(l) => Ok(l.clone()),
        Val::Str(s) => Ok(s.chars().map(|c| Val::Str(c.to_string())).collect()),
        Val::Dict(d) => {
            let mut ks: Vec<String> = d.keys().cloned().collect();
            ks.sort();
            Ok(ks.into_iter().map(Val::Str).collect())
        }
        _ => Err(format!("PYR-ERR-0017|MyraTypeError: {}() expects an iterable collection", fn_name)),
    }
}

fn csv_escape_field(s: &str) -> String {
    if s.contains(',') || s.contains('"') || s.contains('\n') || s.contains('\r') {
        format!("\"{}\"", s.replace('"', "\"\""))
    } else {
        s.to_string()
    }
}

fn utc_now_iso() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let hour = rem / 3600;
    let minute = (rem % 3600) / 60;
    let second = rem % 60;
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = (z - era * 146097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = (yoe as i64) + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = y + if m <= 2 { 1 } else { 0 };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z", year, m, d, hour, minute, second)
}

fn fmt_template(template: &str, args: &[String]) -> Result<String, String> {
    let chars: Vec<char> = template.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    let mut next_auto = 0usize;
    while i < chars.len() {
        if chars[i] == '{' {
            if i + 1 < chars.len() && chars[i + 1] == '{' {
                out.push('{');
                i += 2;
                continue;
            }
            if let Some(rel_end) = chars[i + 1..].iter().position(|&c| c == '}') {
                let spec: String = chars[i + 1..i + 1 + rel_end].iter().collect();
                let idx = if spec.is_empty() {
                    let cur = next_auto;
                    next_auto += 1;
                    cur
                } else if let Ok(n) = spec.parse::<usize>() {
                    n
                } else {
                    return Err(format!("PYR-ERR-0017|MyraTypeError: fmt() unsupported placeholder '{{{}}}'", spec));
                };
                let val = args.get(idx).ok_or_else(|| {
                    format!("PYR-ERR-0016|BoundsError: fmt() missing argument for index {}", idx)
                })?;
                out.push_str(val);
                i += rel_end + 2;
                continue;
            }
            return Err("PYR-ERR-0017|MyraTypeError: fmt() unmatched '{'".into());
        } else if chars[i] == '}' {
            if i + 1 < chars.len() && chars[i + 1] == '}' {
                out.push('}');
                i += 2;
                continue;
            }
            return Err("PYR-ERR-0017|MyraTypeError: fmt() single '}' encountered".into());
        } else {
            out.push(chars[i]);
            i += 1;
        }
    }
    Ok(out)
}

fn parse_err_to_val(err: &str) -> Val {
    if let Some((prefix, msg)) = err.split_once('|') {
        let cat = if msg.starts_with("UnitError") { "UNIT" }
            else if msg.starts_with("ContractError") { "CONTRACT" }
            else if msg.starts_with("MathError") { "MATH" }
            else if msg.starts_with("RadiationError") { "RADIATION" }
            else if msg.starts_with("IOError") { "IO" }
            else if msg.starts_with("MissionFault") { "MISSION" }
            else { "RUNTIME" };
        Val::ErrorVal { message: msg.to_string(), code: prefix.to_string(), category: cat.to_string(), line: 0 }
    } else {
        Val::ErrorVal { message: err.to_string(), code: "PYR-ERR-0021".to_string(), category: "RUNTIME".to_string(), line: 0 }
    }
}

fn is_budget_error(err: &str) -> bool {
    err.contains("BudgetError:") || err.starts_with("PYR-ERR-0013|")
}

#[derive(Clone, Debug)]
struct Bundle {
    priority: i64,
    seq: u64,
    payload: Val,
    created_s: f64,
    ttl_s: f64,
    deliver_at_s: f64,
}
impl PartialEq for Bundle { fn eq(&self, o: &Self) -> bool { self.priority == o.priority && self.seq == o.seq } }
impl Eq for Bundle {}
impl PartialOrd for Bundle { fn partial_cmp(&self, o: &Self) -> Option<Ordering> { Some(self.cmp(o)) } }
impl Ord for Bundle {
    fn cmp(&self, o: &Self) -> Ordering {
        self.priority.cmp(&o.priority).then_with(|| o.seq.cmp(&self.seq))
    }
}

struct ScopeNode {
    parent: Option<usize>,
    values: HashMap<String, Val>,
    consts: HashSet<String>,
}

pub struct Runtime {
    scopes: Vec<ScopeNode>,
    cur_scope: usize,
    tmrs: Vec<TmrVal>,
    dtn_clock_s: f64,
    dtn_seq: u64,
    dtn_delays: HashMap<String, f64>,
    dtn_queues: HashMap<String, BinaryHeap<Bundle>>,
    dtn_dropped: u64,
    budget_stack: Vec<(Option<f64>, Option<i64>)>,
    call_depth: usize,
    pub allow_file_io: bool,
    custom_units: HashMap<String, (f64, Dim, f64)>,
    rng_state: u64,
    // C-ABI / daemon output capture: when Some, program output lines are
    // buffered instead of written to process stdout.
    pub capture: Option<Vec<String>>,
    // Stage 2 sandbox: outbound network (http_get/http_post/redis_command/
    // pg_query) is disabled unless MIRAPGL_ALLOW_NET=1; the daemon and C-ABI
    // force it off regardless of the environment.
    pub allow_net: bool,
    // Whole-program step ceiling for embedding surfaces. Unlike `budget`, a
    // program cannot widen it by opening a nested budget block.
    pub max_steps: Cell<Option<u64>>,
}

const MAX_CALL_DEPTH: usize = 256;

enum Flow { None, Return(Val), Break, Continue }

impl Runtime {
    pub fn new() -> Self {
        let allow_file_io = env::var("MIRAPGL_NO_FILE_IO").map(|v| v != "1").unwrap_or(true);
        Self {
            scopes: vec![ScopeNode { parent: None, values: HashMap::new(), consts: HashSet::new() }],
            cur_scope: 0,
            tmrs: Vec::new(),
            dtn_clock_s: 0.0,
            dtn_seq: 0,
            dtn_delays: HashMap::new(),
            dtn_queues: HashMap::new(),
            dtn_dropped: 0,
            budget_stack: Vec::new(),
            call_depth: 0,
            allow_file_io,
            custom_units: HashMap::new(),
            rng_state: 0x9E37_79B9_7F4A_7C15,
            capture: None,
            allow_net: env::var("MIRAPGL_ALLOW_NET").map(|v| v == "1").unwrap_or(false),
            max_steps: Cell::new(None),
        }
    }
    #[cfg(not(target_arch = "wasm32"))]
    fn require_net(&self) -> Result<(), String> {
        if self.allow_net {
            Ok(())
        } else {
            Err("NetError: network access is disabled (set MIRAPGL_ALLOW_NET=1 to enable)".into())
        }
    }
    /// Route one program output line: captured when embedding, stdout otherwise.
    fn emit_line(&mut self, line: String) {
        match self.capture.as_mut() {
            Some(buf) => buf.push(line),
            None => println!("{}", line),
        }
    }
    fn get(&self, name: &str) -> Result<Val, String> {
        let mut cur = Some(self.cur_scope);
        while let Some(sid) = cur {
            if let Some(v) = self.scopes[sid].values.get(name) { return Ok(v.clone()); }
            cur = self.scopes[sid].parent;
        }
        match name {
            "math_pi" => return Ok(Val::Float(std::f64::consts::PI)),
            "math_e" => return Ok(Val::Float(std::f64::consts::E)),
            _ => {}
        }
        Err(format!("PYR-ERR-0004|MiraPGLError: undefined identifier '{}'", name))
    }
    fn next_u64(&mut self) -> u64 {
        let mut x = if self.rng_state == 0 { 0x9E37_79B9_7F4A_7C15 } else { self.rng_state };
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.rng_state = x;
        x
    }
    fn rand_f64(&mut self) -> f64 {
        let u = self.next_u64();
        (u >> 11) as f64 / ((1u64 << 53) as f64)
    }
    fn display_val(&self, v: &Val) -> String {
        match v {
            Val::Qty(q) => q.display_opt(Some(&self.custom_units)),
            Val::List(l) => format!("[{}]", l.iter().map(|x| self.display_val(x)).collect::<Vec<_>>().join(", ")),
            Val::Dict(d) => {
                let mut keys: Vec<&String> = d.keys().collect();
                keys.sort();
                format!("{{{}}}", keys.into_iter().map(|k| format!("\"{}\": {}", k, self.display_val(&d[k]))).collect::<Vec<_>>().join(", "))
            }
            Val::Uncertain(val, t) => format!("{} +- {}", self.display_val(val), self.display_val(t)),
            Val::StructInst { name, fields } => {
                let mut keys: Vec<&String> = fields.keys().collect();
                keys.sort();
                let inner = keys.into_iter().map(|k| format!("{}={}", k, self.display_val(&fields[k]))).collect::<Vec<_>>().join(", ");
                format!("{}({})", name, inner)
            }
            other => other.display(),
        }
    }
    fn val_as_f64(&self, v: &Val) -> Result<f64, String> {
        match v {
            Val::Qty(q) => Ok(q.number_opt(Some(&self.custom_units))),
            other => other.as_f64(),
        }
    }
    fn val_to_json_with_units(&self, v: &Val) -> String {
        match v {
            Val::Qty(q) => json_escape(&q.display_opt(Some(&self.custom_units))),
            Val::List(items) => format!("[{}]", items.iter().map(|x| self.val_to_json_with_units(x)).collect::<Vec<_>>().join(", ")),
            Val::Dict(map) => {
                let mut keys: Vec<&String> = map.keys().collect();
                keys.sort();
                let pairs: Vec<String> = keys.into_iter().map(|k| format!("{}: {}", json_escape(k), self.val_to_json_with_units(&map[k]))).collect();
                format!("{{{}}}", pairs.join(", "))
            }
            other => val_to_json(other),
        }
    }
    fn find_var_scope(&self, name: &str) -> Option<usize> {
        let mut cur = Some(self.cur_scope);
        while let Some(sid) = cur {
            if self.scopes[sid].values.contains_key(name) {
                return Some(sid);
            }
            cur = self.scopes[sid].parent;
        }
        None
    }
    fn define(&mut self, name: String, val: Val, is_const: bool) -> Result<(), String> {
        if self.scopes[self.cur_scope].consts.contains(&name) {
            return Err(format!("PYR-ERR-0003|ContractError: cannot redeclare constant '{}'", name));
        }
        if is_const { self.scopes[self.cur_scope].consts.insert(name.clone()); }
        self.scopes[self.cur_scope].values.insert(name, val);
        Ok(())
    }
    fn assign(&mut self, name: &str, val: Val) -> Result<(), String> {
        let sid = self.find_var_scope(name)
            .ok_or_else(|| format!("PYR-ERR-0004|MiraPGLError: undefined variable '{}'", name))?;
        if self.scopes[sid].consts.contains(name) {
            return Err(format!("PYR-ERR-0003|MiraPGLError: cannot reassign constant '{}'", name));
        }
        self.scopes[sid].values.insert(name.to_string(), val);
        Ok(())
    }
    fn resolve_index(len: usize, idx: i64) -> Result<usize, String> {
        let resolved = if idx < 0 { len as i64 + idx } else { idx };
        if resolved < 0 || resolved >= len as i64 {
            Err(format!("PYR-ERR-0016|BoundsError: index {} out of range (len {})", idx, len))
        } else {
            Ok(resolved as usize)
        }
    }
    fn assign_target(&mut self, target: &AssignTarget, val: Val) -> Result<(), String> {
        match target {
            AssignTarget::Ident(name) => self.assign(name, val),
            AssignTarget::Index(container_expr, idx_expr) => {
                if let Expr::Ident(name) = container_expr.as_ref() {
                    let sid = self.find_var_scope(name)
                        .ok_or_else(|| format!("PYR-ERR-0004|MiraPGLError: undefined variable '{}'", name))?;
                    if self.scopes[sid].consts.contains(name) {
                        return Err(format!("PYR-ERR-0003|ContractError: cannot mutate constant '{}'", name));
                    }
                    let iv = self.eval(idx_expr)?;
                    match self.scopes[sid].values.get_mut(name) {
                        Some(Val::List(lst)) => {
                            let idx = iv.as_f64()? as i64;
                            let pos = Self::resolve_index(lst.len(), idx)?;
                            lst[pos] = val;
                            return Ok(());
                        }
                        Some(Val::Dict(map)) => {
                            map.insert(iv.display(), val);
                            return Ok(());
                        }
                        _ => return Err("PYR-ERR-0017|MyraTypeError: target does not support item assignment".into()),
                    }
                }
                Err("PYR-ERR-0017|MyraTypeError: nested item assignment target unsupported".into())
            }
            AssignTarget::Member(obj_expr, member) => {
                if let Expr::Ident(name) = obj_expr.as_ref() {
                    let sid = self.find_var_scope(name)
                        .ok_or_else(|| format!("PYR-ERR-0004|MiraPGLError: undefined variable '{}'", name))?;
                    if self.scopes[sid].consts.contains(name) {
                        return Err(format!("PYR-ERR-0003|ContractError: cannot mutate constant '{}'", name));
                    }
                    match self.scopes[sid].values.get_mut(name) {
                        Some(Val::StructInst { fields, name: sname }) => {
                            if !fields.contains_key(member) {
                                return Err(format!("PYR-ERR-0017|MyraTypeError: struct '{}' has no field '{}'", sname, member));
                            }
                            fields.insert(member.clone(), val);
                            return Ok(());
                        }
                        Some(Val::Dict(map)) => {
                            map.insert(member.clone(), val);
                            return Ok(());
                        }
                        _ => return Err(format!("PYR-ERR-0017|MyraTypeError: cannot set attribute '{}'", member)),
                    }
                }
                Err("PYR-ERR-0017|MyraTypeError: nested member assignment target unsupported".into())
            }
        }
    }
    fn eval_target(&mut self, target: &AssignTarget) -> Result<Val, String> {
        match target {
            AssignTarget::Ident(name) => self.get(name),
            AssignTarget::Index(c, idx) => self.eval(&Expr::Index(c.clone(), idx.clone())),
            AssignTarget::Member(c, m) => self.eval(&Expr::Member(c.clone(), m.clone())),
        }
    }
    /// Charge bulk work (e.g. list construction) against the sandbox ceiling.
    fn charge(&self, units: u64) -> Result<(), String> {
        if let Some(left) = self.max_steps.get() {
            let left = left.checked_sub(units).ok_or("PYR-ERR-0013|BudgetError: sandbox step limit exhausted")?;
            self.max_steps.set(Some(left));
        }
        Ok(())
    }
    fn step(&mut self) -> Result<(), String> {
        self.charge(1)?;
        if let Some((_, Some(ref mut s))) = self.budget_stack.last_mut() {
            *s -= 1;
            if *s < 0 { return Err("PYR-ERR-0013|BudgetError: compute step budget exhausted".into()); }
        }
        Ok(())
    }
    fn run(&mut self, stmts: &[Stmt]) -> Result<Flow, String> {
        for s in stmts {
            match self.exec(s)? {
                Flow::None => {}
                other => return Ok(other),
            }
        }
        Ok(Flow::None)
    }
    fn exec(&mut self, stmt: &Stmt) -> Result<Flow, String> {
        self.step()?;
        match stmt {
            Stmt::Let { name, val, is_const } => {
                let v = self.eval(val)?;
                self.define(name.clone(), v, *is_const)?;
                Ok(Flow::None)
            }
            Stmt::Assign { target, val } => {
                let v = self.eval(val)?;
                self.assign_target(target, v)?;
                Ok(Flow::None)
            }
            Stmt::CompoundAssign { target, op, val } => {
                let cur = self.eval_target(target)?;
                let rhs = self.eval(val)?;
                let updated = self.eval_bin(cur, op, rhs)?;
                self.assign_target(target, updated)?;
                Ok(Flow::None)
            }
            Stmt::Expr(e) => { self.eval(e)?; Ok(Flow::None) }
            Stmt::Return(opt) => {
                let v = match opt { Some(e) => self.eval(e)?, None => Val::NoneVal };
                Ok(Flow::Return(v))
            }
            Stmt::Break => Ok(Flow::Break),
            Stmt::Continue => Ok(Flow::Continue),
            Stmt::Fail(e) => {
                let m = self.eval(e)?;
                Err(format!("PYR-ERR-0020|MissionFault: {}", m.display()))
            }
            Stmt::Require(c, m) => {
                if !self.eval(c)?.truthy() {
                    let msg = match m { Some(e) => self.eval(e)?.display(), None => "Precondition failed".into() };
                    return Err(format!("PYR-ERR-0012|ContractError: require failed — {}", msg));
                }
                Ok(Flow::None)
            }
            Stmt::Ensure(c, m) => {
                if !self.eval(c)?.truthy() {
                    let msg = match m { Some(e) => self.eval(e)?.display(), None => "Postcondition failed".into() };
                    return Err(format!("PYR-ERR-0012|ContractError: ensure failed — {}", msg));
                }
                Ok(Flow::None)
            }
            Stmt::If { branches, else_body } => {
                for (c, b) in branches {
                    if self.eval(c)?.truthy() { return self.run(b); }
                }
                if let Some(eb) = else_body { return self.run(eb); }
                Ok(Flow::None)
            }
            Stmt::While { cond, body } => {
                while self.eval(cond)?.truthy() {
                    self.step()?;
                    match self.run(body)? {
                        Flow::Return(v) => return Ok(Flow::Return(v)),
                        Flow::Break => break,
                        Flow::Continue | Flow::None => {}
                    }
                }
                Ok(Flow::None)
            }
            Stmt::For { var, iter, body } => {
                let items: Vec<Val> = match self.eval(iter)? {
                    Val::List(l) => l,
                    Val::Str(s) => s.chars().map(|c| Val::Str(c.to_string())).collect(),
                    Val::Dict(d) => {
                        let mut keys: Vec<String> = d.keys().cloned().collect();
                        keys.sort();
                        keys.into_iter().map(Val::Str).collect()
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: for loop requires list, string, or dict".into()),
                };
                for it in items {
                    self.step()?;
                    self.define(var.clone(), it, false)?;
                    match self.run(body)? {
                        Flow::Return(v) => return Ok(Flow::Return(v)),
                        Flow::Break => break,
                        Flow::Continue | Flow::None => {}
                    }
                }
                Ok(Flow::None)
            }
            Stmt::Match { subject, cases } => {
                let subj = self.eval(subject)?;
                for (pat_opt, body) in cases {
                    match pat_opt {
                        None => return self.run(body),
                        Some(p_expr) => {
                            let pv = self.eval(p_expr)?;
                            if vals_eq(&subj, &pv) {
                                return self.run(body);
                            }
                        }
                    }
                }
                Ok(Flow::None)
            }
            Stmt::Try { try_body, catch_var, catch_body, finally_body } => {
                let mut res = self.run(try_body);
                if let Err(ref err) = res {
                    if !is_budget_error(err) {
                        if let Some(cb) = catch_body {
                            if let Some(var) = catch_var {
                                let ev = parse_err_to_val(err);
                                let _ = self.define(var.clone(), ev, false);
                            }
                            res = self.run(cb);
                        }
                    }
                }
                if let Some(fb) = finally_body {
                    let f_res = self.run(fb)?;
                    if !matches!(f_res, Flow::None) { return Ok(f_res); }
                }
                res
            }
            Stmt::Fn { name, params, body } => {
                self.define(
                    name.clone(),
                    Val::Fn { params: params.clone(), body: body.clone(), closure: self.cur_scope },
                    false,
                )?;
                Ok(Flow::None)
            }
            Stmt::StructDef { name, fields } => {
                let mut evaluated = Vec::new();
                for f in fields {
                    let def_v = match &f.default {
                        Some(e) => Some(self.eval(e)?),
                        None => None,
                    };
                    evaluated.push((f.name.clone(), def_v));
                }
                self.define(name.clone(), Val::StructDef { name: name.clone(), fields: evaluated }, false)?;
                Ok(Flow::None)
            }
            Stmt::UsePkg { package, alias } => {
                let bind = alias.clone().unwrap_or_else(|| package.replace('-', "_"));
                let mut mod_map = HashMap::new();
                match package.as_str() {
                    "astro" => {
                        mod_map.insert("G0".into(), Val::Qty(Quantity::from_unit(9.80665, "mps2")?));
                        mod_map.insert("MARS_G".into(), Val::Qty(Quantity::from_unit(3.72, "mps2")?));
                        mod_map.insert("AU".into(), Val::Qty(Quantity::from_unit(149597870700.0, "m")?));
                        mod_map.insert("MU_EARTH".into(), Val::Float(3.986004418e14));
                        mod_map.insert("MU_MARS".into(), Val::Float(4.282837e13));
                        mod_map.insert("MU_SUN".into(), Val::Float(1.3271244e20));
                        mod_map.insert("hohmann_delta_v".into(), Val::NativeFn("astro.hohmann_delta_v".into()));
                        mod_map.insert("orbital_velocity".into(), Val::NativeFn("astro.orbital_velocity".into()));
                        mod_map.insert("escape_velocity".into(), Val::NativeFn("astro.escape_velocity".into()));
                        mod_map.insert("vis_viva".into(), Val::NativeFn("astro.vis_viva".into()));
                    }
                    "dtn-bpv7" => {
                        let mut prios = HashMap::new();
                        prios.insert("LOW".into(), Val::Int(1));
                        prios.insert("NORMAL".into(), Val::Int(5));
                        prios.insert("HIGH".into(), Val::Int(8));
                        prios.insert("CRITICAL".into(), Val::Int(10));
                        mod_map.insert("PRIORITIES".into(), Val::Dict(prios));
                        mod_map.insert("create_bundle".into(), Val::NativeFn("dtn-bpv7.create_bundle".into()));
                        mod_map.insert("validate_bundle".into(), Val::NativeFn("dtn-bpv7.validate_bundle".into()));
                        mod_map.insert("bundle_hash".into(), Val::NativeFn("dtn-bpv7.bundle_hash".into()));
                    }
                    "tensor" => {
                        for f in ["dot", "norm", "add", "sub", "scale", "matmul", "zeros", "argmax", "softmax", "relu", "sigmoid"] {
                            mod_map.insert(f.into(), Val::NativeFn(format!("tensor.{}", f)));
                        }
                    }
                    "web" => {
                        for f in ["response", "json_response", "ok", "bad_request", "not_found"] {
                            mod_map.insert(f.into(), Val::NativeFn(format!("web.{}", f)));
                        }
                    }
                    "crypto" => {
                        for f in ["sha256", "hmac_sha256", "sign_envelope", "verify_envelope"] {
                            mod_map.insert(f.into(), Val::NativeFn(format!("crypto.{}", f)));
                        }
                    }
                    other => return Err(format!("PYR-ERR-0019|MyraImportError: unknown package '{}'", other)),
                }
                self.define(bind, Val::Dict(mod_map), false)?;
                Ok(Flow::None)
            }
            Stmt::ImportPath { path, .. } => {
                if !self.allow_file_io {
                    return Err(format!("PYR-ERR-0019|MyraImportError: filesystem import '{}' disabled in sandbox mode", path));
                }
                Err(format!("PYR-ERR-0019|MyraImportError: standalone native binary does not support dynamic file import '{}'", path))
            }
            Stmt::TestBlock => Ok(Flow::None),
            Stmt::Budget { energy, steps, body } => {
                let ej = match energy {
                    Some(e) => match self.eval(e)? {
                        Val::Qty(q) => Some(q.si),
                        other => Some(other.as_f64()?),
                    },
                    None => None,
                };
                let st = match steps { Some(s) => Some(self.eval(s)?.as_f64()? as i64), None => None };
                self.budget_stack.push((ej, st));
                let res = self.run(body);
                self.budget_stack.pop();
                res
            }
            Stmt::Mission { name, body } => {
                let header = format!("[MISSION] {}", name);
                self.emit_line(header);
                self.run(body)
            }
            Stmt::Send { payload, channel, priority, ttl } => {
                let p = self.eval(payload)?;
                let ch = self.eval(channel)?.display();
                let prio = match priority { Some(e) => self.eval(e)?.as_f64()? as i64, None => 5 };
                let ttl_s = match ttl {
                    Some(e) => match self.eval(e)? {
                        Val::Qty(q) => q.si,
                        other => other.as_f64()?,
                    },
                    None => 86400.0,
                };
                self.dtn_seq += 1;
                let delay = *self.dtn_delays.get(&ch).unwrap_or(&0.0);
                let b = Bundle { priority: prio, seq: self.dtn_seq, payload: p, created_s: self.dtn_clock_s, ttl_s, deliver_at_s: self.dtn_clock_s + delay };
                self.dtn_queues.entry(ch).or_insert_with(BinaryHeap::new).push(b);
                Ok(Flow::None)
            }
        }
    }
    /// A tolerance is a spread, not a reading: 1 degC of tolerance is 1 K, never 274.15 K.
    /// Mirrors _tolerance_as_delta in mirapgl/runtime.py.
    fn tolerance_delta(&self, q: Quantity) -> Quantity {
        let offset = q.unit.as_deref()
            .and_then(|u| self.custom_units.get(u).copied().or_else(|| unit_def(u)))
            .map_or(0.0, |(_, _, offset)| offset);
        if offset == 0.0 { return Quantity { si: q.si.abs(), ..q }; }
        Quantity { si: (q.si - offset).abs(), dim: q.dim, unit: Some(format_dim(q.dim)) }
    }
    fn make_uncertain(&self, v: Val, t: Val) -> Result<Val, String> {
        match (v, t) {
            (Val::Qty(qv), Val::Qty(qt)) => {
                if qv.dim != qt.dim {
                    return Err(format!("PYR-ERR-0001|UnitError: cannot combine [{}] +- [{}]", format_dim(qv.dim), format_dim(qt.dim)));
                }
                let abs_qt = self.tolerance_delta(qt);
                Ok(Val::Uncertain(Box::new(Val::Qty(qv)), Box::new(Val::Qty(abs_qt))))
            }
            (Val::Qty(qv), other) => {
                let f = self.val_as_f64(&other)?.abs();
                let qt = self.tolerance_delta(Quantity::from_unit_opt(f, qv.unit.as_deref().unwrap_or("m"), Some(&self.custom_units))?);
                Ok(Val::Uncertain(Box::new(Val::Qty(qv)), Box::new(Val::Qty(qt))))
            }
            (val, tol) => {
                let vf = val.as_f64()?;
                let tf = tol.as_f64()?.abs();
                Ok(Val::Uncertain(Box::new(Val::Float(vf)), Box::new(Val::Float(tf))))
            }
        }
    }
    fn eval(&mut self, expr: &Expr) -> Result<Val, String> {
        match expr {
            Expr::Int(n) => Ok(Val::Int(*n)),
            Expr::Float(f) => Ok(Val::Float(*f)),
            Expr::Qty(v, u) => Ok(Val::Qty(Quantity::from_unit_opt(*v, u, Some(&self.custom_units))?)),
            Expr::Str(s) => Ok(Val::Str(s.clone())),
            Expr::FStr(parts) => {
                let mut out = String::new();
                for (is_expr, expr_opt, fmt_opt, lit_text) in parts {
                    if !is_expr {
                        out.push_str(lit_text);
                    } else if let Some(ex) = expr_opt {
                        let mut v = self.eval(ex)?;
                        if let Val::Tmr(id) = v { v = self.tmrs[id].scrub()?; }
                        if let Some(spec) = fmt_opt {
                            if let Some(prec_s) = spec.strip_prefix('.').and_then(|s| s.strip_suffix('f')) {
                                if let Ok(p) = prec_s.parse::<usize>() {
                                    match v {
                                        Val::Qty(q) => {
                                            let u = q.unit.clone().unwrap_or_else(|| format_dim(q.dim));
                                            out.push_str(&format!("{:.*} {}", p, q.number_opt(Some(&self.custom_units)), u));
                                            continue;
                                        }
                                        other => {
                                            let num = self.val_as_f64(&other)?;
                                            out.push_str(&format!("{:.*}", p, num));
                                            continue;
                                        }
                                    }
                                }
                            }
                        }
                        out.push_str(&self.display_val(&v));
                    }
                }
                Ok(Val::Str(out))
            }
            Expr::Bool(b) => Ok(Val::Bool(*b)),
            Expr::NoneVal => Ok(Val::NoneVal),
            Expr::Ident(n) => self.get(n),
            Expr::Lambda { params, body } => Ok(Val::Lambda { params: params.clone(), body: body.clone(), closure: self.cur_scope }),
            Expr::List(els) => {
                let mut out = Vec::new();
                for e in els { out.push(self.eval(e)?); }
                Ok(Val::List(out))
            }
            Expr::Dict(pairs) => {
                let mut m = HashMap::new();
                for (k, v) in pairs { m.insert(self.eval(k)?.display(), self.eval(v)?); }
                Ok(Val::Dict(m))
            }
            Expr::Uncertain(v, t) => {
                let lv = self.eval(v)?;
                let rv = self.eval(t)?;
                self.make_uncertain(lv, rv)
            }
            Expr::Receive(ch_expr) => {
                let ch = self.eval(ch_expr)?.display();
                if let Some(q) = self.dtn_queues.get_mut(&ch) {
                    let mut deferred = Vec::new();
                    let mut chosen = None;
                    while let Some(b) = q.pop() {
                        if self.dtn_clock_s - b.created_s > b.ttl_s { self.dtn_dropped += 1; continue; }
                        if self.dtn_clock_s >= b.deliver_at_s { chosen = Some(b.payload); break; }
                        deferred.push(b);
                    }
                    for d in deferred { q.push(d); }
                    return Ok(chosen.unwrap_or(Val::NoneVal));
                }
                Ok(Val::NoneVal)
            }
            Expr::Unary(op, inner) => {
                let mut v = self.eval(inner)?;
                if let Val::Tmr(id) = v { v = self.tmrs[id].scrub()?; }
                match op.as_str() {
                    "not" => Ok(Val::Bool(!v.truthy())),
                    "-" => match v {
                        Val::Int(n) => Ok(Val::Int(n.checked_neg().ok_or_else(|| "PYR-ERR-0015|MathError: integer overflow in unary '-'".to_string())?)),
                        Val::Float(f) => Ok(Val::Float(-f)),
                        Val::Qty(q) => Ok(Val::Qty(Quantity { si: -q.si, dim: q.dim, unit: q.unit })),
                        Val::Uncertain(val, tol) => {
                            let neg_v = match *val {
                                Val::Int(n) => Val::Int(n.checked_neg().ok_or_else(|| "PYR-ERR-0015|MathError: integer overflow in unary '-'".to_string())?),
                                Val::Float(f) => Val::Float(-f),
                                Val::Qty(q) => Val::Qty(Quantity { si: -q.si, dim: q.dim, unit: q.unit }),
                                _ => return Err("Cannot negate uncertain value".into()),
                            };
                            Ok(Val::Uncertain(Box::new(neg_v), tol))
                        }
                        _ => Err("PYR-ERR-0017|MyraTypeError: cannot negate value".into()),
                    },
                    _ => Err(format!("Unknown unary op {}", op)),
                }
            }
            Expr::Binary(l, op, r) => {
                if op == "and" {
                    let lv = self.eval(l)?;
                    return if !lv.truthy() { Ok(lv) } else { self.eval(r) };
                }
                if op == "or" {
                    let lv = self.eval(l)?;
                    return if lv.truthy() { Ok(lv) } else { self.eval(r) };
                }
                let mut lv = self.eval(l)?;
                let mut rv = self.eval(r)?;
                if let Val::Tmr(id) = lv { lv = self.tmrs[id].scrub()?; }
                if let Val::Tmr(id) = rv { rv = self.tmrs[id].scrub()?; }
                self.eval_bin(lv, op, rv)
            }
            Expr::Index(t, idx) => {
                let tv = self.eval(t)?;
                let iv = self.eval(idx)?;
                match (tv, iv) {
                    (Val::List(l), Val::Int(i)) => {
                        let pos = Self::resolve_index(l.len(), i)?;
                        Ok(l[pos].clone())
                    }
                    (Val::Str(s), Val::Int(i)) => {
                        let chars: Vec<char> = s.chars().collect();
                        let pos = Self::resolve_index(chars.len(), i)?;
                        Ok(Val::Str(chars[pos].to_string()))
                    }
                    (Val::Dict(d), k) => d.get(&k.display()).cloned().ok_or_else(|| "PYR-ERR-0016|BoundsError: key not found".into()),
                    _ => Err("PYR-ERR-0017|MyraTypeError: invalid index operation".into()),
                }
            }
            Expr::Slice { target, start, stop, step } => {
                let tv = self.eval(target)?;
                let st_opt = match start { Some(e) => Some(self.eval(e)?.as_f64()? as i64), None => None };
                let sp_opt = match stop { Some(e) => Some(self.eval(e)?.as_f64()? as i64), None => None };
                let step_v = match step { Some(e) => self.eval(e)?.as_f64()? as i64, None => 1 };
                if step_v == 0 { return Err("PYR-ERR-0015|MathError: slice step cannot be zero".into()); }

                let slice_indices = |len: usize| -> Vec<usize> {
                    let n = len as i64;
                    let norm = |idx: i64| -> i64 {
                        let mut x = idx;
                        if x < 0 { x += n; }
                        if step_v > 0 { x.clamp(0, n) } else { x.clamp(-1, n - 1) }
                    };
                    let mut i = match st_opt {
                        Some(s) => norm(s),
                        None => if step_v > 0 { 0 } else { n - 1 },
                    };
                    let end = match sp_opt {
                        Some(s) => norm(s),
                        None => if step_v > 0 { n } else { -1 },
                    };
                    let mut idxs = Vec::new();
                    if step_v > 0 {
                        while i < end { if i >= 0 && i < n { idxs.push(i as usize); } i += step_v; }
                    } else {
                        while i > end { if i >= 0 && i < n { idxs.push(i as usize); } i += step_v; }
                    }
                    idxs
                };

                match tv {
                    Val::List(l) => Ok(Val::List(slice_indices(l.len()).into_iter().map(|i| l[i].clone()).collect())),
                    Val::Str(s) => {
                        let chars: Vec<char> = s.chars().collect();
                        let res: String = slice_indices(chars.len()).into_iter().map(|i| chars[i]).collect();
                        Ok(Val::Str(res))
                    }
                    _ => Err("PYR-ERR-0017|MyraTypeError: cannot slice non-sequence".into()),
                }
            }
            Expr::Member(t, m) => {
                let tv = self.eval(t)?;
                self.eval_member_val(tv, m)
            }
            Expr::Call(callee, arg_exprs, kw_exprs) => {
                if let Expr::Member(target, method) = callee.as_ref() {
                    let tv = self.eval(target)?;
                    let mut args = Vec::new();
                    for a in arg_exprs { args.push(self.eval(a)?); }
                    let mut kwargs = Vec::new();
                    for (k, ke) in kw_exprs { kwargs.push((k.clone(), self.eval(ke)?)); }
                    if let Val::Qty(ref q) = tv {
                        if method == "to" {
                            if args.len() != 1 || !kwargs.is_empty() {
                                return Err("PYR-ERR-0005|ArityError: Quantity.to(unit) expects 1 arg".into());
                            }
                            return Ok(Val::Qty(q.to_unit_opt(&args[0].display(), Some(&self.custom_units))?));
                        }
                    }
                    if let Val::Tmr(id) = tv {
                        if method == "write" {
                            if args.len() != 1 || !kwargs.is_empty() {
                                return Err("PYR-ERR-0005|ArityError: TMR.write(val) expects 1 arg".into());
                            }
                            let v = args[0].clone();
                            self.tmrs[id].replicas = [Box::new(v.clone()), Box::new(v.clone()), Box::new(v)];
                            return Ok(Val::NoneVal);
                        }
                    }
                    if let Val::Outcome { ok, ref payload } = tv {
                        if method == "unwrap_or" {
                            if args.len() != 1 || !kwargs.is_empty() {
                                return Err("PYR-ERR-0005|ArityError: Result.unwrap_or(default) expects 1 arg".into());
                            }
                            return Ok(if ok { (**payload).clone() } else { args[0].clone() });
                        }
                    }
                    if let Val::Uncertain(ref v, ref tol) = tv {
                        if method == "within" {
                            if !kwargs.is_empty() {
                                return Err("PYR-ERR-0005|ArityError: Uncertain.within() does not accept kwargs".into());
                            }
                            let min_v = self.eval_bin((**v).clone(), "-", (**tol).clone())?;
                            let max_v = self.eval_bin((**v).clone(), "+", (**tol).clone())?;
                            if args.len() == 2 {
                                let ok_lo = self.eval_bin(min_v, ">=", args[0].clone())?.truthy();
                                let ok_hi = self.eval_bin(max_v, "<=", args[1].clone())?.truthy();
                                return Ok(Val::Bool(ok_lo && ok_hi));
                            } else if args.len() == 1 {
                                let zero = match min_v {
                                    Val::Qty(ref q) => Val::Qty(Quantity { si: 0.0, dim: q.dim, unit: q.unit.clone() }),
                                    _ => Val::Float(0.0),
                                };
                                let ok_lo = self.eval_bin(min_v, ">=", zero)?.truthy();
                                let ok_hi = self.eval_bin(max_v, "<=", args[0].clone())?.truthy();
                                return Ok(Val::Bool(ok_lo && ok_hi));
                            } else {
                                return Err("PYR-ERR-0005|ArityError: Uncertain.within() expects 1 or 2 args".into());
                            }
                        }
                    }
                    let fn_val = self.eval_member_val(tv, method)?;
                    return self.call_val(fn_val, args, kwargs);
                }
                let mut args = Vec::new();
                for a in arg_exprs { args.push(self.eval(a)?); }
                let mut kwargs = Vec::new();
                for (k, ke) in kw_exprs { kwargs.push((k.clone(), self.eval(ke)?)); }
                if let Expr::Ident(name) = callee.as_ref() {
                    if let Ok(fn_val) = self.get(name) {
                        return self.call_val(fn_val, args, kwargs);
                    }
                    if matches!(name.as_str(), "append" | "pop" | "extend" | "del_key" | "insert" | "remove_at") {
                        if let Some(Expr::Ident(var_name)) = arg_exprs.first() {
                            if let Some(sid) = self.find_var_scope(var_name) {
                                if self.scopes[sid].consts.contains(var_name) {
                                    return Err(format!("PYR-ERR-0003|ContractError: cannot mutate constant '{}'", var_name));
                                }
                                if !kwargs.is_empty() {
                                    return Err(format!("PYR-ERR-0005|ArityError: {}() does not accept keyword arguments", name));
                                }
                                match name.as_str() {
                                    "append" => {
                                        if args.len() != 2 {
                                            return Err("PYR-ERR-0005|ArityError: append(list, item) expects 2 args".into());
                                        }
                                        if let Some(Val::List(lst)) = self.scopes[sid].values.get_mut(var_name) {
                                            lst.push(args[1].clone());
                                            return Ok(Val::List(lst.clone()));
                                        }
                                        return Err("PYR-ERR-0017|MyraTypeError: append() expects a list".into());
                                    }
                                    "extend" => {
                                        if args.len() != 2 {
                                            return Err("PYR-ERR-0005|ArityError: extend(list, other) expects 2 args".into());
                                        }
                                        let extra = iter_to_vec(&args[1], "extend")?;
                                        if let Some(Val::List(lst)) = self.scopes[sid].values.get_mut(var_name) {
                                            lst.extend(extra);
                                            return Ok(Val::List(lst.clone()));
                                        }
                                        return Err("PYR-ERR-0017|MyraTypeError: extend() expects a list as first argument".into());
                                    }
                                    "pop" => {
                                        if args.is_empty() || args.len() > 3 {
                                            return Err("PYR-ERR-0005|ArityError: pop() expects 1..3 args".into());
                                        }
                                        let is_list = matches!(self.scopes[sid].values.get(var_name), Some(Val::List(_)));
                                        if is_list {
                                            if args.len() > 2 {
                                                return Err("PYR-ERR-0005|ArityError: pop(list[, index]) expects 1 or 2 args".into());
                                            }
                                            let len = match self.scopes[sid].values.get(var_name) {
                                                Some(Val::List(lst)) => lst.len(),
                                                _ => 0,
                                            };
                                            if len == 0 {
                                                return Err("PYR-ERR-0016|BoundsError: pop() from empty list".into());
                                            }
                                            let idx = if args.len() == 2 { args[1].as_f64()? as i64 } else { -1 };
                                            let pos = Self::resolve_index(len, idx)?;
                                            if let Some(Val::List(lst)) = self.scopes[sid].values.get_mut(var_name) {
                                                return Ok(lst.remove(pos));
                                            }
                                        } else if matches!(self.scopes[sid].values.get(var_name), Some(Val::Dict(_))) {
                                            if args.len() < 2 {
                                                return Err("PYR-ERR-0017|MyraTypeError: pop() on dict requires a key".into());
                                            }
                                            let k = self.display_val(&args[1]);
                                            if let Some(Val::Dict(map)) = self.scopes[sid].values.get_mut(var_name) {
                                                if let Some(v) = map.remove(&k) {
                                                    return Ok(v);
                                                }
                                            }
                                            if args.len() == 3 {
                                                return Ok(args[2].clone());
                                            }
                                            return Err(format!("PYR-ERR-0016|BoundsError: key '{}' not found in dict", k));
                                        } else {
                                            return Err("PYR-ERR-0017|MyraTypeError: pop() expects a list or dict".into());
                                        }
                                    }
                                    "del_key" => {
                                        if args.len() != 2 {
                                            return Err("PYR-ERR-0005|ArityError: del_key(dict, key) expects 2 args".into());
                                        }
                                        let k = self.display_val(&args[1]);
                                        if let Some(Val::Dict(map)) = self.scopes[sid].values.get_mut(var_name) {
                                            if map.remove(&k).is_some() {
                                                return Ok(Val::Dict(map.clone()));
                                            }
                                        }
                                        return Err(format!("PYR-ERR-0016|BoundsError: del_key() key '{}' not found in dict", k));
                                    }
                                    "insert" => {
                                        if args.len() != 3 {
                                            return Err("PYR-ERR-0005|ArityError: insert(list, index, item) expects 3 args".into());
                                        }
                                        let idx = args[1].as_f64()? as i64;
                                        if let Some(Val::List(lst)) = self.scopes[sid].values.get_mut(var_name) {
                                            let len = lst.len() as i64;
                                            if idx < 0 || idx > len {
                                                return Err(format!("PYR-ERR-0016|BoundsError: insert() index {} out of range for length {}", idx, len));
                                            }
                                            lst.insert(idx as usize, args[2].clone());
                                            return Ok(Val::List(lst.clone()));
                                        }
                                        return Err("PYR-ERR-0017|MyraTypeError: insert() expects a list".into());
                                    }
                                    "remove_at" => {
                                        if args.len() != 2 {
                                            return Err("PYR-ERR-0005|ArityError: remove_at(list, index) expects 2 args".into());
                                        }
                                        let idx = args[1].as_f64()? as i64;
                                        if let Some(Val::List(lst)) = self.scopes[sid].values.get_mut(var_name) {
                                            let len = lst.len() as i64;
                                            if idx < 0 || idx >= len {
                                                return Err(format!("PYR-ERR-0016|BoundsError: remove_at() index {} out of range for length {}", idx, len));
                                            }
                                            return Ok(lst.remove(idx as usize));
                                        }
                                        return Err("PYR-ERR-0017|MyraTypeError: remove_at() expects a list".into());
                                    }
                                    _ => {}
                                }
                            }
                        }
                    }
                    if let Some(res) = self.call_builtin(name, &args, &kwargs)? {
                        return Ok(res);
                    }
                }
                let fn_val = self.eval(callee)?;
                self.call_val(fn_val, args, kwargs)
            }
        }
    }
    fn eval_member_val(&self, tv: Val, m: &str) -> Result<Val, String> {
        match tv {
            Val::Qty(q) => match m {
                "si" => Ok(Val::Float(q.si)),
                "value" => Ok(Val::Float(q.number_opt(Some(&self.custom_units)))),
                "unit" => Ok(Val::Str(q.unit.unwrap_or_else(|| format_dim(q.dim)))),
                _ => Err(format!("PYR-ERR-0017|MyraTypeError: Quantity has no field '{}'", m)),
            },
            Val::Tmr(id) => match m {
                "healed" => Ok(Val::Int(self.tmrs[id].healed as i64)),
                "replicas" => Ok(Val::List(self.tmrs[id].replicas.iter().map(|b| (**b).clone()).collect())),
                _ => Err(format!("PYR-ERR-0017|MyraTypeError: TMR has no field '{}'", m)),
            },
            Val::Uncertain(v, tol) => match m {
                "value" => Ok(*v),
                "tol" => Ok(*tol),
                "min" => self.eval_bin(*v, "-", *tol),
                "max" => self.eval_bin(*v, "+", *tol),
                _ => Err(format!("PYR-ERR-0017|MyraTypeError: Uncertain has no field '{}'", m)),
            },
            Val::ErrorVal { message, code, category, line } => match m {
                "message" => Ok(Val::Str(message)),
                "code" => Ok(Val::Str(code)),
                "category" => Ok(Val::Str(category)),
                "line" => Ok(Val::Int(line)),
                _ => Err(format!("PYR-ERR-0017|MyraTypeError: Error has no field '{}'", m)),
            },
            Val::StructInst { fields, name } => fields.get(m).cloned().ok_or_else(|| format!("PYR-ERR-0017|MyraTypeError: struct '{}' has no field '{}'", name, m)),
            Val::Outcome { ok, payload } => match m {
                "is_ok" => Ok(Val::Bool(ok)),
                "is_err" => Ok(Val::Bool(!ok)),
                "value" => Ok(if ok { *payload } else { Val::NoneVal }),
                "error" => Ok(if ok { Val::NoneVal } else { *payload }),
                _ => Err(format!("PYR-ERR-0017|MyraTypeError: Result has no member '{}'", m)),
            },
            Val::Dict(map) => map.get(m).cloned().ok_or_else(|| format!("PYR-ERR-0016|BoundsError: key '{}' not found", m)),
            _ => Err(format!("PYR-ERR-0017|MyraTypeError: object has no member '{}'", m)),
        }
    }
    fn call_val(&mut self, fn_val: Val, args: Vec<Val>, kwargs: Vec<(String, Val)>) -> Result<Val, String> {
        match fn_val {
            Val::Fn { params, body, closure } => {
                if self.call_depth >= MAX_CALL_DEPTH {
                    return Err(format!("PYR-ERR-0013|BudgetError: max recursion depth ({}) exceeded", MAX_CALL_DEPTH));
                }
                if args.len() > params.len() {
                    return Err(format!("PYR-ERR-0005|ArityError: expected {} args, got {}", params.len(), args.len()));
                }
                let mut scope = HashMap::new();
                for (p, a) in params.iter().zip(args.iter()) {
                    scope.insert(p.clone(), a.clone());
                }
                for (k, v) in kwargs {
                    if !params.contains(&k) {
                        return Err(format!("PYR-ERR-0005|ArityError: unexpected kwarg '{}'", k));
                    }
                    if scope.contains_key(&k) {
                        return Err(format!("PYR-ERR-0005|ArityError: multiple values for argument '{}'", k));
                    }
                    scope.insert(k, v);
                }
                if scope.len() != params.len() {
                    return Err(format!("PYR-ERR-0005|ArityError: expected {} args, got {}", params.len(), scope.len()));
                }
                let sid = self.scopes.len();
                self.scopes.push(ScopeNode { parent: Some(closure), values: scope, consts: HashSet::new() });
                let prev_scope = self.cur_scope;
                self.cur_scope = sid;
                self.call_depth += 1;
                let res = self.run(&body);
                self.cur_scope = prev_scope;
                self.call_depth -= 1;
                match res? { Flow::Return(v) => Ok(v), _ => Ok(Val::NoneVal) }
            }
            Val::Lambda { params, body, closure } => {
                if self.call_depth >= MAX_CALL_DEPTH {
                    return Err(format!("PYR-ERR-0013|BudgetError: max recursion depth ({}) exceeded", MAX_CALL_DEPTH));
                }
                if !kwargs.is_empty() {
                    return Err("PYR-ERR-0005|ArityError: lambda does not accept keyword arguments".into());
                }
                if args.len() != params.len() {
                    return Err(format!("PYR-ERR-0005|ArityError: lambda expected {}, got {}", params.len(), args.len()));
                }
                let mut scope = HashMap::new();
                for (p, a) in params.into_iter().zip(args.into_iter()) { scope.insert(p, a); }
                let sid = self.scopes.len();
                self.scopes.push(ScopeNode { parent: Some(closure), values: scope, consts: HashSet::new() });
                let prev_scope = self.cur_scope;
                self.cur_scope = sid;
                self.call_depth += 1;
                let res = self.eval(&body);
                self.cur_scope = prev_scope;
                self.call_depth -= 1;
                res
            }
            Val::NativeFn(fn_name) => self.call_native_pkg_fn(&fn_name, &args, &kwargs),
            Val::StructDef { name, fields } => {
                let mut map = HashMap::new();
                for (i, a) in args.iter().enumerate() {
                    if i >= fields.len() { return Err(format!("PYR-ERR-0005|ArityError: struct '{}' too many args", name)); }
                    map.insert(fields[i].0.clone(), a.clone());
                }
                for (k, v) in kwargs {
                    if !fields.iter().any(|(fnm, _)| fnm == &k) {
                        return Err(format!("PYR-ERR-0017|MyraTypeError: struct '{}' has no field '{}'", name, k));
                    }
                    map.insert(k, v);
                }
                for (fnm, def_opt) in fields {
                    if !map.contains_key(&fnm) {
                        if let Some(dv) = def_opt { map.insert(fnm, dv); }
                        else { return Err(format!("PYR-ERR-0017|MyraTypeError: struct '{}' missing field '{}'", name, fnm)); }
                    }
                }
                Ok(Val::StructInst { name, fields: map })
            }
            _ => Err("PYR-ERR-0017|MyraTypeError: object is not callable".into()),
        }
    }
    fn call_native_pkg_fn(&self, fn_name: &str, args: &[Val], kwargs: &[(String, Val)]) -> Result<Val, String> {
        if !kwargs.is_empty() {
            return Err(format!("PYR-ERR-0005|ArityError: {}() does not accept keyword arguments", fn_name));
        }
        match fn_name {
            "astro.hohmann_delta_v" => {
                if args.len() < 2 || args.len() > 3 {
                    return Err("PYR-ERR-0005|ArityError: astro.hohmann_delta_v() expects 2 or 3 args".into());
                }
                let r1_v = args[0].as_si_or_f64()?;
                let r2_v = args[1].as_si_or_f64()?;
                let mu_v = if args.len() == 3 { args[2].as_si_or_f64()? } else { 3.986004418e14 };
                if r1_v <= 0.0 || r2_v <= 0.0 || mu_v <= 0.0 {
                    return Err("PYR-ERR-0015|MathError: astro.hohmann_delta_v() requires positive radii and mu".into());
                }
                let dv1 = (mu_v / r1_v).sqrt() * ((2.0 * r2_v / (r1_v + r2_v)).sqrt() - 1.0);
                let dv2 = (mu_v / r2_v).sqrt() * (1.0 - (2.0 * r1_v / (r1_v + r2_v)).sqrt());
                Ok(Val::Qty(Quantity { si: dv1.abs() + dv2.abs(), dim: [1, -1, 0, 0, 0], unit: Some("mps".into()) }))
            }
            "astro.orbital_velocity" => {
                if args.is_empty() || args.len() > 2 {
                    return Err("PYR-ERR-0005|ArityError: astro.orbital_velocity() expects 1 or 2 args".into());
                }
                let r_v = args[0].as_si_or_f64()?;
                let mu_v = if args.len() == 2 { args[1].as_si_or_f64()? } else { 3.986004418e14 };
                if r_v <= 0.0 || mu_v <= 0.0 {
                    return Err("PYR-ERR-0015|MathError: astro.orbital_velocity() requires positive r and mu".into());
                }
                Ok(Val::Qty(Quantity { si: (mu_v / r_v).sqrt(), dim: [1, -1, 0, 0, 0], unit: Some("mps".into()) }))
            }
            "astro.escape_velocity" => {
                if args.is_empty() || args.len() > 2 {
                    return Err("PYR-ERR-0005|ArityError: astro.escape_velocity() expects 1 or 2 args".into());
                }
                let r_v = args[0].as_si_or_f64()?;
                let mu_v = if args.len() == 2 { args[1].as_si_or_f64()? } else { 3.986004418e14 };
                if r_v <= 0.0 || mu_v <= 0.0 {
                    return Err("PYR-ERR-0015|MathError: astro.escape_velocity() requires positive r and mu".into());
                }
                Ok(Val::Qty(Quantity { si: (2.0 * mu_v / r_v).sqrt(), dim: [1, -1, 0, 0, 0], unit: Some("mps".into()) }))
            }
            "astro.vis_viva" => {
                if args.len() < 2 || args.len() > 3 {
                    return Err("PYR-ERR-0005|ArityError: astro.vis_viva() expects 2 or 3 args".into());
                }
                let r_v = args[0].as_si_or_f64()?;
                let a_v = args[1].as_si_or_f64()?;
                let mu_v = if args.len() == 3 { args[2].as_si_or_f64()? } else { 3.986004418e14 };
                if r_v <= 0.0 || a_v == 0.0 {
                    return Err("PYR-ERR-0015|MathError: astro.vis_viva() requires positive r and non-zero a".into());
                }
                let val = mu_v * (2.0 / r_v - 1.0 / a_v);
                if val < 0.0 {
                    return Err("PYR-ERR-0015|MathError: astro.vis_viva() domain error: negative v^2".into());
                }
                Ok(Val::Qty(Quantity { si: val.sqrt(), dim: [1, -1, 0, 0, 0], unit: Some("mps".into()) }))
            }
            "dtn-bpv7.create_bundle" => {
                if args.len() < 2 || args.len() > 4 {
                    return Err("PYR-ERR-0005|ArityError: dtn-bpv7.create_bundle() expects 2..4 args".into());
                }
                let prio = if args.len() >= 3 { args[2].as_f64()? as i64 } else { 5 };
                let ttl_s = if args.len() == 4 { args[3].as_si_or_f64()? } else { 86400.0 };
                let digest = sha256_hex(val_to_json(&args[0]).as_bytes());
                let mut m = HashMap::new();
                m.insert("version".into(), Val::Int(7));
                m.insert("payload".into(), args[0].clone());
                m.insert("destination".into(), Val::Str(args[1].display()));
                m.insert("priority".into(), Val::Int(prio));
                m.insert("ttl_s".into(), Val::Float(ttl_s));
                m.insert("checksum".into(), Val::Str(digest[..16].to_string()));
                Ok(Val::Dict(m))
            }
            "dtn-bpv7.validate_bundle" => {
                if args.len() != 1 {
                    return Err("PYR-ERR-0005|ArityError: dtn-bpv7.validate_bundle() expects 1 arg".into());
                }
                let ok = match &args[0] {
                    Val::Dict(d) => matches!(d.get("version"), Some(Val::Int(7)))
                        && d.contains_key("payload")
                        && d.contains_key("destination"),
                    _ => false,
                };
                Ok(Val::Bool(ok))
            }
            "dtn-bpv7.bundle_hash" => {
                if args.len() != 1 {
                    return Err("PYR-ERR-0005|ArityError: dtn-bpv7.bundle_hash() expects 1 arg".into());
                }
                Ok(Val::Str(sha256_hex(val_to_json(&args[0]).as_bytes())))
            }
            "tensor.dot" => {
                if args.len() != 2 {
                    return Err("PYR-ERR-0005|ArityError: tensor.dot() expects 2 args".into());
                }
                match (&args[0], &args[1]) {
                    (Val::List(a), Val::List(b)) if a.len() == b.len() => {
                        let all_ints = a.iter().all(|x| matches!(x, Val::Int(_)))
                            && b.iter().all(|y| matches!(y, Val::Int(_)));
                        if all_ints {
                            let mut acc_i: Option<i64> = Some(0);
                            for (x, y) in a.iter().zip(b.iter()) {
                                if let (Val::Int(xi), Val::Int(yi)) = (x, y) {
                                    acc_i = acc_i.and_then(|s| xi.checked_mul(*yi).and_then(|p| s.checked_add(p)));
                                }
                            }
                            if let Some(v) = acc_i {
                                return Ok(Val::Int(v));
                            }
                        }
                        let mut acc = 0.0;
                        for (x, y) in a.iter().zip(b.iter()) { acc += x.as_f64()? * y.as_f64()?; }
                        Ok(Val::Float(acc))
                    }
                    _ => Err("PYR-ERR-0017|MyraTypeError: tensor.dot() expects equal-length lists".into()),
                }
            }
            "tensor.norm" => {
                if args.len() != 1 {
                    return Err("PYR-ERR-0005|ArityError: tensor.norm() expects 1 arg".into());
                }
                match &args[0] {
                    Val::List(a) => {
                        let mut acc = 0.0;
                        for x in a { let v = x.as_f64()?; acc += v * v; }
                        Ok(Val::Float(acc.sqrt()))
                    }
                    _ => Err("PYR-ERR-0017|MyraTypeError: tensor.norm() expects a list".into()),
                }
            }
            "tensor.add" | "tensor.sub" => {
                if args.len() != 2 {
                    return Err(format!("PYR-ERR-0005|ArityError: {}() expects 2 args", fn_name));
                }
                let is_add = fn_name == "tensor.add";
                match (&args[0], &args[1]) {
                    (Val::List(a), Val::List(b)) if a.len() == b.len() => {
                        let mut out = Vec::with_capacity(a.len());
                        for (x, y) in a.iter().zip(b.iter()) {
                            let xv = x.as_f64()?;
                            let yv = y.as_f64()?;
                            out.push(Val::Float(if is_add { xv + yv } else { xv - yv }));
                        }
                        Ok(Val::List(out))
                    }
                    _ => Err(format!("PYR-ERR-0017|MyraTypeError: {}() expects equal-length lists", fn_name)),
                }
            }
            "tensor.scale" => {
                if args.len() != 2 {
                    return Err("PYR-ERR-0005|ArityError: tensor.scale() expects 2 args".into());
                }
                let s = args[1].as_f64()?;
                match &args[0] {
                    Val::List(a) => {
                        let mut out = Vec::with_capacity(a.len());
                        for x in a { out.push(Val::Float(x.as_f64()? * s)); }
                        Ok(Val::List(out))
                    }
                    _ => Err("PYR-ERR-0017|MyraTypeError: tensor.scale() expects a list".into()),
                }
            }
            "tensor.matmul" => {
                if args.len() != 2 {
                    return Err("PYR-ERR-0005|ArityError: tensor.matmul() expects 2 args".into());
                }
                match (&args[0], &args[1]) {
                    (Val::List(a), Val::List(b)) if !a.is_empty() && !b.is_empty() => {
                        let mut mat_a = Vec::with_capacity(a.len());
                        for row in a {
                            match row {
                                Val::List(r) => mat_a.push(r.iter().map(|v| v.as_f64()).collect::<Result<Vec<f64>, String>>()?),
                                _ => return Err("PYR-ERR-0017|MyraTypeError: tensor.matmul() expects 2D lists".into()),
                            }
                        }
                        let mut mat_b = Vec::with_capacity(b.len());
                        for row in b {
                            match row {
                                Val::List(r) => mat_b.push(r.iter().map(|v| v.as_f64()).collect::<Result<Vec<f64>, String>>()?),
                                _ => return Err("PYR-ERR-0017|MyraTypeError: tensor.matmul() expects 2D lists".into()),
                            }
                        }
                        let rows_a = mat_a.len();
                        let cols_a = mat_a[0].len();
                        let rows_b = mat_b.len();
                        let cols_b = mat_b[0].len();
                        if mat_a.iter().any(|r| r.len() != cols_a) || mat_b.iter().any(|r| r.len() != cols_b) || cols_a != rows_b {
                            return Err("PYR-ERR-0017|MyraTypeError: tensor.matmul() shape mismatch".into());
                        }
                        let mut out = Vec::with_capacity(rows_a);
                        for i in 0..rows_a {
                            let mut row = Vec::with_capacity(cols_b);
                            for j in 0..cols_b {
                                let mut acc = 0.0;
                                for k in 0..cols_a { acc += mat_a[i][k] * mat_b[k][j]; }
                                row.push(Val::Float(acc));
                            }
                            out.push(Val::List(row));
                        }
                        Ok(Val::List(out))
                    }
                    _ => Err("PYR-ERR-0017|MyraTypeError: tensor.matmul() expects non-empty 2D lists".into()),
                }
            }
            "tensor.zeros" => {
                if args.is_empty() || args.len() > 2 {
                    return Err("PYR-ERR-0005|ArityError: tensor.zeros() expects 1 or 2 args".into());
                }
                let n = args[0].as_f64()? as i64;
                if n < 0 { return Err("PYR-ERR-0016|BoundsError: tensor.zeros() negative size".into()); }
                if args.len() == 1 {
                    Ok(Val::List(vec![Val::Float(0.0); n as usize]))
                } else {
                    let cols = args[1].as_f64()? as i64;
                    if cols < 0 { return Err("PYR-ERR-0016|BoundsError: tensor.zeros() negative cols".into()); }
                    Ok(Val::List(vec![Val::List(vec![Val::Float(0.0); cols as usize]); n as usize]))
                }
            }
            "tensor.argmax" => {
                if args.len() != 1 {
                    return Err("PYR-ERR-0005|ArityError: tensor.argmax() expects 1 arg".into());
                }
                match &args[0] {
                    Val::List(a) if !a.is_empty() => {
                        let mut best_i = 0usize;
                        let mut best_v = a[0].as_f64()?;
                        for (i, item) in a.iter().enumerate().skip(1) {
                            let v = item.as_f64()?;
                            if v > best_v { best_v = v; best_i = i; }
                        }
                        Ok(Val::Int(best_i as i64))
                    }
                    _ => Err("PYR-ERR-0016|BoundsError: tensor.argmax() expects a non-empty list".into()),
                }
            }
            "tensor.softmax" => {
                if args.len() != 1 {
                    return Err("PYR-ERR-0005|ArityError: tensor.softmax() expects 1 arg".into());
                }
                match &args[0] {
                    Val::List(a) if !a.is_empty() => {
                        let mut vals = Vec::with_capacity(a.len());
                        let mut m = f64::NEG_INFINITY;
                        for item in a {
                            let v = item.as_f64()?;
                            if v > m { m = v; }
                            vals.push(v);
                        }
                        let exps: Vec<f64> = vals.into_iter().map(|x| (x - m).exp()).collect();
                        let s: f64 = exps.iter().sum();
                        Ok(Val::List(exps.into_iter().map(|e| Val::Float(e / s)).collect()))
                    }
                    _ => Err("PYR-ERR-0016|BoundsError: tensor.softmax() expects a non-empty list".into()),
                }
            }
            "tensor.relu" => {
                if args.len() != 1 {
                    return Err("PYR-ERR-0005|ArityError: tensor.relu() expects 1 arg".into());
                }
                Ok(Val::Float(args[0].as_f64()?.max(0.0)))
            }
            "tensor.sigmoid" => {
                if args.len() != 1 {
                    return Err("PYR-ERR-0005|ArityError: tensor.sigmoid() expects 1 arg".into());
                }
                let x = args[0].as_f64()?.clamp(-500.0, 500.0);
                Ok(Val::Float(1.0 / (1.0 + (-x).exp())))
            }
            "web.response" => {
                if args.len() < 2 || args.len() > 3 {
                    return Err("PYR-ERR-0005|ArityError: web.response() expects 2 or 3 args".into());
                }
                let mut m = HashMap::new();
                m.insert("status".into(), Val::Int(args[0].as_f64()? as i64));
                m.insert("body".into(), args[1].clone());
                let headers = if args.len() == 3 {
                    args[2].clone()
                } else {
                    let mut hm = HashMap::new();
                    hm.insert("Content-Type".into(), Val::Str("application/json".into()));
                    Val::Dict(hm)
                };
                m.insert("headers".into(), headers);
                Ok(Val::Dict(m))
            }
            "web.json_response" => {
                if args.is_empty() || args.len() > 2 {
                    return Err("PYR-ERR-0005|ArityError: web.json_response() expects 1 or 2 args".into());
                }
                let status = if args.len() == 2 { args[1].as_f64()? as i64 } else { 200 };
                let mut hm = HashMap::new();
                hm.insert("Content-Type".into(), Val::Str("application/json".into()));
                let mut m = HashMap::new();
                m.insert("status".into(), Val::Int(status));
                m.insert("body".into(), Val::Str(val_to_json(&args[0])));
                m.insert("headers".into(), Val::Dict(hm));
                Ok(Val::Dict(m))
            }
            "web.ok" => {
                if args.len() != 1 {
                    return Err("PYR-ERR-0005|ArityError: web.ok() expects 1 arg".into());
                }
                let mut m = HashMap::new();
                m.insert("status".into(), Val::Int(200));
                m.insert("body".into(), args[0].clone());
                Ok(Val::Dict(m))
            }
            "web.bad_request" | "web.not_found" => {
                if args.len() > 1 {
                    return Err(format!("PYR-ERR-0005|ArityError: {}() expects 0 or 1 arg", fn_name));
                }
                let is_400 = fn_name == "web.bad_request";
                let default_msg = if is_400 { "Bad request" } else { "Not found" };
                let msg = if args.is_empty() { default_msg.to_string() } else { args[0].display() };
                let mut m = HashMap::new();
                m.insert("status".into(), Val::Int(if is_400 { 400 } else { 404 }));
                m.insert("error".into(), Val::Str(msg));
                Ok(Val::Dict(m))
            }
            "crypto.sha256" => {
                if args.len() != 1 {
                    return Err("PYR-ERR-0005|ArityError: crypto.sha256() expects 1 arg".into());
                }
                Ok(Val::Str(sha256_hex(args[0].display().as_bytes())))
            }
            "crypto.hmac_sha256" => {
                if args.len() != 2 {
                    return Err("PYR-ERR-0005|ArityError: crypto.hmac_sha256() expects 2 args".into());
                }
                Ok(Val::Str(hmac_sha256_hex(args[0].display().as_bytes(), args[1].display().as_bytes())))
            }
            "crypto.sign_envelope" => {
                if args.len() != 2 {
                    return Err("PYR-ERR-0005|ArityError: crypto.sign_envelope() expects 2 args".into());
                }
                let encoded = val_to_json(&args[0]);
                let sig = hmac_sha256_hex(args[1].display().as_bytes(), encoded.as_bytes());
                let mut m = HashMap::new();
                m.insert("payload".into(), args[0].clone());
                m.insert("hmac_sha256".into(), Val::Str(sig));
                Ok(Val::Dict(m))
            }
            "crypto.verify_envelope" => {
                if args.len() != 2 {
                    return Err("PYR-ERR-0005|ArityError: crypto.verify_envelope() expects 2 args".into());
                }
                let ok = match &args[0] {
                    Val::Dict(d) => {
                        if let (Some(payload), Some(sig)) = (d.get("payload"), d.get("hmac_sha256")) {
                            let encoded = val_to_json(payload);
                            let expected = hmac_sha256_hex(args[1].display().as_bytes(), encoded.as_bytes());
                            const_time_eq(&expected, &sig.display())
                        } else {
                            false
                        }
                    }
                    _ => false,
                };
                Ok(Val::Bool(ok))
            }
            other => Err(format!("PYR-ERR-0017|MyraTypeError: unknown native package function '{}'", other)),
        }
    }
    fn call_builtin(&mut self, name: &str, args: &[Val], kwargs: &[(String, Val)]) -> Result<Option<Val>, String> {
        let out = match name {
            "print" | "show" => {
                let line = args.iter().map(|a| self.display_val(a)).collect::<Vec<_>>().join(" ");
                self.emit_line(line);
                Val::NoneVal
            }
            "len" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: len() expects 1 arg".into()); }
                match &args[0] {
                    Val::List(l) => Val::Int(l.len() as i64),
                    Val::Str(s) => Val::Int(s.chars().count() as i64),
                    Val::Dict(d) => Val::Int(d.len() as i64),
                    _ => return Err("PYR-ERR-0017|MyraTypeError: len() unsupported type".into()),
                }
            }
            "range" => {
                let (s, e, step) = match args.len() {
                    1 => (0, args[0].as_f64()? as i64, 1),
                    2 => (args[0].as_f64()? as i64, args[1].as_f64()? as i64, 1),
                    3 => (args[0].as_f64()? as i64, args[1].as_f64()? as i64, args[2].as_f64()? as i64),
                    _ => return Err("PYR-ERR-0005|ArityError: range() expects 1..3 args".into()),
                };
                if step == 0 { return Err("PYR-ERR-0015|MathError: range() step cannot be zero".into()); }
                let span = if step > 0 { e as i128 - s as i128 } else { s as i128 - e as i128 };
                let count = if span <= 0 { 0 } else { (span - 1) / (step as i128).abs() + 1 };
                if count > 10_000_000 {
                    return Err("PYR-ERR-0013|BudgetError: range() size exceeds limit (10,000,000)".into());
                }
                self.charge(count as u64)?;
                let v: Vec<Val> = (0..count).map(|i| Val::Int((s as i128 + i * step as i128) as i64)).collect();
                Val::List(v)
            }
            "abs" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: abs() expects 1 arg".into()); }
                match &args[0] {
                    Val::Int(n) => Val::Int(n.checked_abs().ok_or_else(|| "PYR-ERR-0015|MathError: integer overflow in abs()".to_string())?),
                    Val::Float(f) => Val::Float(f.abs()),
                    Val::Qty(q) => Val::Qty(Quantity { si: q.si.abs(), dim: q.dim, unit: q.unit.clone() }),
                    _ => return Err("PYR-ERR-0017|MyraTypeError: abs() expects number".into()),
                }
            }
            "round" => {
                if args.is_empty() || args.len() > 2 { return Err("PYR-ERR-0005|ArityError: round() expects 1 or 2 args".into()); }
                let d_kw = kwargs.iter().find(|(k, _)| k == "digits").map(|(_, v)| v);
                let d = if let Some(dv) = d_kw { dv.as_f64()? as i32 }
                    else if args.len() > 1 { args[1].as_f64()? as i32 } else { 2 };
                if let Val::Qty(q) = &args[0] {
                    Val::Qty(q.rounded_opt(d, Some(&self.custom_units)))
                } else {
                    let f = args[0].as_f64()?;
                    let p = 10f64.powi(d);
                    let r = (f * p).round() / p;
                    if d == 0 { Val::Int(r as i64) } else { Val::Float(r) }
                }
            }
            "int" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: int() expects 1 arg".into()); }
                Val::Int(self.val_as_f64(&args[0])? as i64)
            }
            "float" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: float() expects 1 arg".into()); }
                Val::Float(self.val_as_f64(&args[0])?)
            }
            "str" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: str() expects 1 arg".into()); }
                Val::Str(self.display_val(&args[0]))
            }
            "clamp" => {
                if args.len() != 3 { return Err("PYR-ERR-0005|ArityError: clamp(x, lo, hi) expects 3 args".into()); }
                let x = args[0].as_f64()?;
                let lo = args[1].as_f64()?;
                let hi = args[2].as_f64()?;
                Val::Float(x.max(lo).min(hi))
            }
            "lerp" => {
                if args.len() != 3 { return Err("PYR-ERR-0005|ArityError: lerp(a, b, t) expects 3 args".into()); }
                let a = args[0].as_f64()?;
                let b = args[1].as_f64()?;
                let t = args[2].as_f64()?;
                Val::Float(a + (b - a) * t)
            }
            "math_sin" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: math_sin() expects 1 arg".into()); }
                Val::Float(args[0].as_f64()?.sin())
            }
            "math_cos" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: math_cos() expects 1 arg".into()); }
                Val::Float(args[0].as_f64()?.cos())
            }
            "math_tan" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: math_tan() expects 1 arg".into()); }
                Val::Float(args[0].as_f64()?.tan())
            }
            "math_asin" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: math_asin() expects 1 arg".into()); }
                let x = args[0].as_f64()?;
                if !(-1.0..=1.0).contains(&x) { return Err("PYR-ERR-0015|MathError: math_asin domain error".into()); }
                Val::Float(x.asin())
            }
            "math_acos" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: math_acos() expects 1 arg".into()); }
                let x = args[0].as_f64()?;
                if !(-1.0..=1.0).contains(&x) { return Err("PYR-ERR-0015|MathError: math_acos domain error".into()); }
                Val::Float(x.acos())
            }
            "math_atan2" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: math_atan2(y, x) expects 2 args".into()); }
                Val::Float(args[0].as_f64()?.atan2(args[1].as_f64()?))
            }
            "math_sqrt" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: math_sqrt() expects 1 arg".into()); }
                let x = args[0].as_f64()?;
                if x < 0.0 { return Err("PYR-ERR-0015|MathError: math_sqrt() of negative number".into()); }
                Val::Float(x.sqrt())
            }
            "math_pow" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: math_pow(x, y) expects 2 args".into()); }
                Val::Float(args[0].as_f64()?.powf(args[1].as_f64()?))
            }
            "math_exp" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: math_exp() expects 1 arg".into()); }
                Val::Float(args[0].as_f64()?.exp())
            }
            "math_log" => {
                if args.is_empty() || args.len() > 2 { return Err("PYR-ERR-0005|ArityError: math_log(x[, base]) expects 1 or 2 args".into()); }
                let x = args[0].as_f64()?;
                if x <= 0.0 { return Err("PYR-ERR-0015|MathError: math_log() domain error".into()); }
                if args.len() > 1 { Val::Float(x.log(args[1].as_f64()?)) } else { Val::Float(x.ln()) }
            }
            "math_floor" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: math_floor() expects 1 arg".into()); }
                Val::Int(args[0].as_f64()?.floor() as i64)
            }
            "math_ceil" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: math_ceil() expects 1 arg".into()); }
                Val::Int(args[0].as_f64()?.ceil() as i64)
            }
            "min" => {
                if args.is_empty() { return Err("PYR-ERR-0005|ArityError: min() expects at least 1 arg".into()); }
                let items = if args.len() == 1 {
                    match &args[0] { Val::List(l) => l.clone(), _ => args.to_vec() }
                } else { args.to_vec() };
                if items.is_empty() { return Err("PYR-ERR-0016|BoundsError: min() empty".into()); }
                let mut best = items[0].clone();
                for it in &items[1..] { if vals_cmp(it, &best)? == Ordering::Less { best = it.clone(); } }
                best
            }
            "max" => {
                if args.is_empty() { return Err("PYR-ERR-0005|ArityError: max() expects at least 1 arg".into()); }
                let items = if args.len() == 1 {
                    match &args[0] { Val::List(l) => l.clone(), _ => args.to_vec() }
                } else { args.to_vec() };
                if items.is_empty() { return Err("PYR-ERR-0016|BoundsError: max() empty".into()); }
                let mut best = items[0].clone();
                for it in &items[1..] { if vals_cmp(it, &best)? == Ordering::Greater { best = it.clone(); } }
                best
            }
            "sum" => {
                if args.is_empty() || args.len() > 2 { return Err("PYR-ERR-0005|ArityError: sum(iterable[, start]) expects 1 or 2 args".into()); }
                let items = match &args[0] { Val::List(l) => l, _ => return Err("PYR-ERR-0017|MyraTypeError: sum() expects list".into()) };
                let mut acc = if args.len() > 1 { args[1].clone() } else if items.is_empty() { Val::Int(0) } else { items[0].clone() };
                let start_i = if args.len() > 1 || items.is_empty() { 0 } else { 1 };
                for it in &items[start_i..] { acc = self.eval_bin(acc, "+", it.clone())?; }
                acc
            }
            "quantity" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: quantity(val, unit) expects 2 args".into()); }
                Val::Qty(Quantity::from_unit_opt(self.val_as_f64(&args[0])?, &args[1].display(), Some(&self.custom_units))?)
            }
            "define_unit" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: define_unit(name, scale_qty) expects 2 args".into()); }
                let uname = match &args[0] {
                    Val::Str(s) => s.clone(),
                    _ => return Err("PYR-ERR-0001|UnitError: define_unit() unit name must be a string".into()),
                };
                let valid_ident = !uname.is_empty()
                    && uname.chars().next().map(|c| c.is_ascii_alphabetic() || c == '_').unwrap_or(false)
                    && uname.chars().all(|c| c.is_ascii_alphanumeric() || c == '_');
                if !valid_ident {
                    return Err(format!("PYR-ERR-0001|UnitError: invalid custom unit name '{}'", uname));
                }
                match &args[1] {
                    Val::Qty(q) => {
                        if q.si == 0.0 {
                            return Err(format!("PYR-ERR-0001|UnitError: custom unit '{}' cannot have zero scale", uname));
                        }
                        self.custom_units.insert(uname.clone(), (q.si, q.dim, 0.0));
                    }
                    Val::Int(_) | Val::Float(_) => {
                        let scale = args[1].as_f64()?;
                        if scale == 0.0 {
                            return Err(format!("PYR-ERR-0001|UnitError: custom unit '{}' cannot have zero scale", uname));
                        }
                        self.custom_units.insert(uname.clone(), (scale, DIM_NONE, 0.0));
                    }
                    other => {
                        return Err(format!("PYR-ERR-0001|UnitError: define_unit() expects a Quantity or number scale, got {}", other.display()));
                    }
                }
                Val::Str(uname)
            }
            "set_seed" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: set_seed(seed) expects 1 arg".into()); }
                match &args[0] {
                    Val::Int(s) => {
                        let mut z = (*s as u64).wrapping_add(0x9E37_79B9_7F4A_7C15);
                        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
                        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
                        z ^= z >> 31;
                        self.rng_state = if z == 0 { 0x9E37_79B9_7F4A_7C15 } else { z };
                        Val::Int(*s)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: set_seed() expects an integer".into()),
                }
            }
            "rand" => {
                if !args.is_empty() { return Err("PYR-ERR-0005|ArityError: rand() expects 0 args".into()); }
                Val::Float(self.rand_f64())
            }
            "rand_range" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: rand_range(lo, hi) expects 2 args".into()); }
                match (&args[0], &args[1]) {
                    (Val::Int(a), Val::Int(b)) => {
                        if a > b {
                            return Err(format!("PYR-ERR-0015|MathError: rand_range() requires lo <= hi, got {} > {}", a, b));
                        }
                        let span = (*b as i128) - (*a as i128) + 1;
                        let r = self.rand_f64();
                        let offset = ((r * (span as f64)).floor() as i128).min(span - 1);
                        Val::Int((*a as i128 + offset) as i64)
                    }
                    (Val::Int(_) | Val::Float(_), Val::Int(_) | Val::Float(_)) => {
                        let lo = args[0].as_f64()?;
                        let hi = args[1].as_f64()?;
                        if lo > hi {
                            return Err(format!("PYR-ERR-0015|MathError: rand_range() requires lo <= hi, got {} > {}", lo, hi));
                        }
                        Val::Float(lo + self.rand_f64() * (hi - lo))
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: rand_range() expects numeric arguments".into()),
                }
            }
            "json_encode" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: json_encode() expects 1 arg".into()); }
                Val::Str(self.val_to_json_with_units(&args[0]))
            }
            "json_decode" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: json_decode() expects 1 arg".into()); }
                json_decode(&args[0].display())?
            }
            "csv_parse" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: csv_parse() expects 1 arg".into()); }
                csv_parse(&args[0].display())
            }
            "csv_encode" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: csv_encode() expects 1 arg".into()); }
                match &args[0] {
                    Val::List(rows) => {
                        let mut lines = Vec::with_capacity(rows.len());
                        for row in rows {
                            match row {
                                Val::List(cols) => {
                                    let cells: Vec<String> = cols.iter().map(|c| csv_escape_field(&self.display_val(c))).collect();
                                    lines.push(cells.join(","));
                                }
                                other => lines.push(csv_escape_field(&self.display_val(other))),
                            }
                        }
                        let mut out_csv = lines.join("\n");
                        if !rows.is_empty() { out_csv.push('\n'); }
                        Val::Str(out_csv)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: csv_encode() expects a list of rows".into()),
                }
            }
            "sha256_hash" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: sha256_hash() expects 1 arg".into()); }
                Val::Str(sha256_hex(self.display_val(&args[0]).as_bytes()))
            }
            "hmac_sha256" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: hmac_sha256(key, msg) expects 2 args".into()); }
                Val::Str(hmac_sha256_hex(self.display_val(&args[0]).as_bytes(), self.display_val(&args[1]).as_bytes()))
            }
            "utc_now" => {
                if !args.is_empty() { return Err("PYR-ERR-0005|ArityError: utc_now() expects 0 args".into()); }
                // wasm32-unknown-unknown has no clock; SystemTime::now would trap.
                if cfg!(target_arch = "wasm32") { return Err("PYR-ERR-0018|IOError: utc_now() is unavailable in the browser runtime".into()); }
                Val::Str(utc_now_iso())
            }
            "vec_dot" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: vec_dot(a, b) expects 2 args".into()); }
                match (&args[0], &args[1]) {
                    (Val::List(a), Val::List(b)) => {
                        if a.len() != b.len() { return Err("PYR-ERR-0016|BoundsError: vec_dot() length mismatch".into()); }
                        let mut acc = 0.0;
                        for (x, y) in a.iter().zip(b.iter()) { acc += x.as_f64()? * y.as_f64()?; }
                        Val::Float(acc)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: vec_dot() expects two lists".into()),
                }
            }
            "vec_norm" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: vec_norm() expects 1 arg".into()); }
                match &args[0] {
                    Val::List(a) => {
                        let mut acc = 0.0;
                        for x in a.iter() { let v = x.as_f64()?; acc += v * v; }
                        Val::Float(acc.sqrt())
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: vec_norm() expects a list".into()),
                }
            }
            "keys" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: keys() expects 1 arg".into()); }
                match &args[0] {
                    Val::Dict(d) => { let mut k: Vec<String> = d.keys().cloned().collect(); k.sort(); Val::List(k.into_iter().map(Val::Str).collect()) }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: keys() expects dict".into()),
                }
            }
            "values" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: values() expects 1 arg".into()); }
                match &args[0] {
                    Val::Dict(d) => { let mut k: Vec<String> = d.keys().cloned().collect(); k.sort(); Val::List(k.into_iter().map(|key| d[&key].clone()).collect()) }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: values() expects dict".into()),
                }
            }
            "items" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: items() expects 1 arg".into()); }
                match &args[0] {
                    Val::Dict(d) => {
                        let mut k: Vec<String> = d.keys().cloned().collect();
                        k.sort();
                        Val::List(k.into_iter().map(|key| Val::List(vec![Val::Str(key.clone()), d[&key].clone()])).collect())
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: items() expects dict".into()),
                }
            }
            "has_key" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: has_key(dict, key) expects 2 args".into()); }
                match &args[0] {
                    Val::Dict(d) => Val::Bool(d.contains_key(&args[1].display())),
                    _ => return Err("PYR-ERR-0017|MyraTypeError: has_key() expects dict".into()),
                }
            }
            "sorted" => {
                if args.is_empty() || args.len() > 3 {
                    return Err("PYR-ERR-0005|ArityError: sorted(iterable[, reverse[, key]]) expects 1..3 args".into());
                }
                let items = iter_to_vec(&args[0], "sorted")?;
                let rev_kw = kwargs.iter().find(|(k, _)| k == "reverse").map(|(_, v)| v.truthy());
                let rev = rev_kw.unwrap_or_else(|| args.get(1).map(|v| v.truthy()).unwrap_or(false));
                let key_kw = kwargs.iter().find(|(k, _)| k == "key").map(|(_, v)| v.clone());
                let key_fn = key_kw.or_else(|| args.get(2).cloned()).filter(|v| !matches!(v, Val::NoneVal));
                if let Some(kfn) = key_fn {
                    let mut keyed: Vec<(Val, usize, Val)> = Vec::with_capacity(items.len());
                    for (idx, it) in items.into_iter().enumerate() {
                        let kv = self.call_val(kfn.clone(), vec![it.clone()], Vec::new())?;
                        keyed.push((kv, idx, it));
                    }
                    let mut cmp_err: Option<String> = None;
                    keyed.sort_by(|a, b| {
                        if cmp_err.is_some() { return Ordering::Equal; }
                        match vals_cmp(&a.0, &b.0) {
                            Ok(ord) => ord.then_with(|| a.1.cmp(&b.1)),
                            Err(e) => { cmp_err = Some(e); Ordering::Equal }
                        }
                    });
                    if let Some(e) = cmp_err { return Err(e); }
                    let mut out: Vec<Val> = keyed.into_iter().map(|(_, _, v)| v).collect();
                    if rev { out.reverse(); }
                    Val::List(out)
                } else {
                    let mut keyed: Vec<(usize, Val)> = items.into_iter().enumerate().collect();
                    let mut cmp_err: Option<String> = None;
                    keyed.sort_by(|a, b| {
                        if cmp_err.is_some() { return Ordering::Equal; }
                        match vals_cmp(&a.1, &b.1) {
                            Ok(ord) => ord.then_with(|| a.0.cmp(&b.0)),
                            Err(e) => { cmp_err = Some(e); Ordering::Equal }
                        }
                    });
                    if let Some(e) = cmp_err { return Err(e); }
                    let mut out: Vec<Val> = keyed.into_iter().map(|(_, v)| v).collect();
                    if rev { out.reverse(); }
                    Val::List(out)
                }
            }
            "reversed" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: reversed() expects 1 arg".into()); }
                match &args[0] {
                    Val::Str(s) => Val::Str(s.chars().rev().collect()),
                    other => {
                        let mut items = iter_to_vec(other, "reversed")?;
                        items.reverse();
                        Val::List(items)
                    }
                }
            }
            "enumerate" => {
                if args.is_empty() || args.len() > 2 {
                    return Err("PYR-ERR-0005|ArityError: enumerate(iterable[, start]) expects 1 or 2 args".into());
                }
                let start = if args.len() > 1 { args[1].as_f64()? as i64 } else { 0 };
                let items = iter_to_vec(&args[0], "enumerate")?;
                Val::List(items.into_iter().enumerate().map(|(i, v)| Val::List(vec![Val::Int(start + i as i64), v])).collect())
            }
            "zip" => {
                if args.is_empty() {
                    Val::List(Vec::new())
                } else {
                    let mut seqs = Vec::with_capacity(args.len());
                    for a in args {
                        seqs.push(iter_to_vec(a, "zip")?);
                    }
                    let min_len = seqs.iter().map(|s| s.len()).min().unwrap_or(0);
                    let mut out = Vec::with_capacity(min_len);
                    for i in 0..min_len {
                        let mut row = Vec::with_capacity(seqs.len());
                        for s in &seqs { row.push(s[i].clone()); }
                        out.push(Val::List(row));
                    }
                    Val::List(out)
                }
            }
            "map" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: map(fn, iterable) expects 2 args".into()); }
                let items = iter_to_vec(&args[1], "map")?;
                let mut out = Vec::with_capacity(items.len());
                for it in items {
                    out.push(self.call_val(args[0].clone(), vec![it], Vec::new())?);
                }
                Val::List(out)
            }
            "filter" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: filter(fn, iterable) expects 2 args".into()); }
                let items = iter_to_vec(&args[1], "filter")?;
                let mut out = Vec::new();
                for it in items {
                    if self.call_val(args[0].clone(), vec![it.clone()], Vec::new())?.truthy() {
                        out.push(it);
                    }
                }
                Val::List(out)
            }
            "reduce" => {
                if args.len() < 2 || args.len() > 3 {
                    return Err("PYR-ERR-0005|ArityError: reduce(fn, iterable[, initial]) expects 2 or 3 args".into());
                }
                let items = iter_to_vec(&args[1], "reduce")?;
                let mut it = items.into_iter();
                let mut acc = if args.len() == 3 {
                    args[2].clone()
                } else {
                    it.next().ok_or_else(|| "PYR-ERR-0016|BoundsError: reduce() of empty sequence with no initial value".to_string())?
                };
                for el in it {
                    acc = self.call_val(args[0].clone(), vec![acc, el], Vec::new())?;
                }
                acc
            }
            "any" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: any() expects 1 arg".into()); }
                let items = iter_to_vec(&args[0], "any")?;
                Val::Bool(items.iter().any(|x| x.truthy()))
            }
            "all" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: all() expects 1 arg".into()); }
                let items = iter_to_vec(&args[0], "all")?;
                Val::Bool(items.iter().all(|x| x.truthy()))
            }
            "unique" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: unique() expects 1 arg".into()); }
                let items = iter_to_vec(&args[0], "unique")?;
                let mut out = Vec::new();
                for el in items {
                    if !out.iter().any(|existing| vals_eq(existing, &el)) {
                        out.push(el);
                    }
                }
                Val::List(out)
            }
            // ---- Stage 1 (V19): richer map/list/string primitives ----
            "get" => {
                if args.len() < 2 || args.len() > 3 { return Err("PYR-ERR-0005|ArityError: get(dict, key[, default]) expects 2 or 3 args".into()); }
                match &args[0] {
                    Val::Dict(d) => match d.get(&args[1].display()) {
                        Some(v) => v.clone(),
                        None => args.get(2).cloned().unwrap_or(Val::NoneVal),
                    },
                    _ => return Err("PYR-ERR-0017|MyraTypeError: get() expects a dict".into()),
                }
            }
            "merge" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: merge(a, b) expects 2 args".into()); }
                match (&args[0], &args[1]) {
                    (Val::Dict(a), Val::Dict(b)) => {
                        let mut out = a.clone();
                        for (k, v) in b.iter() { out.insert(k.clone(), v.clone()); }
                        Val::Dict(out)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: merge() expects two dicts".into()),
                }
            }
            "map_copy" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: map_copy(dict) expects 1 arg".into()); }
                match &args[0] {
                    Val::Dict(d) => Val::Dict(d.clone()),
                    _ => return Err("PYR-ERR-0017|MyraTypeError: map_copy() expects a dict".into()),
                }
            }
            "index_of" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: index_of(list, item) expects 2 args".into()); }
                match &args[0] {
                    Val::List(items) => {
                        let mut found = -1i64;
                        for (idx, el) in items.iter().enumerate() {
                            if vals_eq(el, &args[1]) { found = idx as i64; break; }
                        }
                        Val::Int(found)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: index_of() expects a list".into()),
                }
            }
            "first" | "last" => {
                if args.len() != 1 { return Err(format!("PYR-ERR-0005|ArityError: {}(seq) expects 1 arg", name)); }
                match &args[0] {
                    Val::List(items) => {
                        if items.is_empty() {
                            return Err(format!("PYR-ERR-0016|BoundsError: {}() from empty sequence", name));
                        }
                        if name == "first" { items[0].clone() } else { items[items.len() - 1].clone() }
                    }
                    Val::Str(s) => {
                        let chars: Vec<char> = s.chars().collect();
                        if chars.is_empty() {
                            return Err(format!("PYR-ERR-0016|BoundsError: {}() from empty sequence", name));
                        }
                        if name == "first" { Val::Str(chars[0].to_string()) } else { Val::Str(chars[chars.len() - 1].to_string()) }
                    }
                    _ => return Err(format!("PYR-ERR-0017|MyraTypeError: {}() expects a list or string", name)),
                }
            }
            "flatten" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: flatten(nested) expects 1 arg".into()); }
                match &args[0] {
                    Val::List(items) => {
                        let mut out = Vec::new();
                        for el in items {
                            match el {
                                Val::List(inner) => out.extend(inner.iter().cloned()),
                                other => out.push(other.clone()),
                            }
                        }
                        Val::List(out)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: flatten() expects a list of lists".into()),
                }
            }
            "chunk" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: chunk(list, size) expects 2 args".into()); }
                match &args[0] {
                    Val::List(items) => {
                        let n = args[1].as_f64()? as i64;
                        if n <= 0 { return Err("PYR-ERR-0015|MathError: chunk() size must be positive".into()); }
                        let n = n as usize;
                        let mut out: Vec<Val> = Vec::new();
                        for piece in items.chunks(n) {
                            out.push(Val::List(piece.to_vec()));
                        }
                        Val::List(out)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: chunk() expects a list".into()),
                }
            }
            "count" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: count(seq, item) expects 2 args".into()); }
                match &args[0] {
                    Val::List(items) => {
                        let mut n = 0i64;
                        for el in items.iter() {
                            if vals_eq(el, &args[1]) { n += 1; }
                        }
                        Val::Int(n)
                    }
                    Val::Str(s) => {
                        let sub = args[1].display();
                        if sub.is_empty() { return Err("PYR-ERR-0017|MyraTypeError: count() substring cannot be empty".into()); }
                        Val::Int(s.matches(sub.as_str()).count() as i64)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: count() expects a list or string".into()),
                }
            }
            "find" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: find(s, sub) expects 2 args".into()); }
                let s = args[0].display();
                let sub = args[1].display();
                let idx = match s.find(sub.as_str()) {
                    Some(byte_idx) => s[..byte_idx].chars().count() as i64,
                    None => -1,
                };
                Val::Int(idx)
            }
            "count_sub" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: count_sub(s, sub) expects 2 args".into()); }
                let s = args[0].display();
                let sub = args[1].display();
                if sub.is_empty() { return Err("PYR-ERR-0017|MyraTypeError: count_sub() substring cannot be empty".into()); }
                Val::Int(s.matches(sub.as_str()).count() as i64)
            }
            "repeat" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: repeat(s, n) expects 2 args".into()); }
                let s = args[0].display();
                let times = args[1].as_f64()? as i64;
                if times < 0 { return Err("PYR-ERR-0015|MathError: repeat() count must be >= 0".into()); }
                if times.saturating_mul(s.chars().count() as i64) > 1_000_000 {
                    return Err("PYR-ERR-0013|BudgetError: repeat() result exceeds 1,000,000 characters".into());
                }
                Val::Str(s.repeat(times as usize))
            }
            "pad_left" | "pad_right" => {
                if args.len() < 2 || args.len() > 3 { return Err(format!("PYR-ERR-0005|ArityError: {}(s, width[, fill]) expects 2 or 3 args", name)); }
                let s = args[0].display();
                let width = args[1].as_f64()? as usize;
                let fill = if args.len() == 3 { args[2].display() } else { " ".to_string() };
                let fill_chars: Vec<char> = fill.chars().collect();
                if fill_chars.len() != 1 { return Err("PYR-ERR-0017|MyraTypeError: pad fill must be a single character".into()); }
                let fill = fill_chars[0];
                let len = s.chars().count();
                if width > 10_000_000 { return Err(format!("PYR-ERR-0013|BudgetError: {}() width exceeds limit (10,000,000)", name)); }
                let pad = fill.to_string().repeat(width.saturating_sub(len));
                if name == "pad_left" { Val::Str(format!("{}{}", pad, s)) } else { Val::Str(format!("{}{}", s, pad)) }
            }
            "char_at" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: char_at(s, index) expects 2 args".into()); }
                let s = args[0].display();
                let chars: Vec<char> = s.chars().collect();
                let idx = args[1].as_f64()? as i64;
                if idx < 0 || idx >= chars.len() as i64 {
                    return Err(format!("PYR-ERR-0016|BoundsError: char_at() index {} out of range for length {}", idx, chars.len()));
                }
                Val::Str(chars[idx as usize].to_string())
            }
            "split_lines" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: split_lines(s) expects 1 arg".into()); }
                let s = args[0].display();
                let mut lines: Vec<Val> = s
                    .split('\n')
                    .map(|l| l.strip_suffix('\r').unwrap_or(l))
                    .map(|l| Val::Str(l.to_string()))
                    .collect();
                if s.ends_with('\n') || s.ends_with('\r') {
                    lines.pop();
                }
                Val::List(lines)
            }
            "ok" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: ok(value) expects 1 arg".into()); }
                Val::Outcome { ok: true, payload: Box::new(args[0].clone()) }
            }
            "err" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: err(message) expects 1 arg".into()); }
                if matches!(args[0], Val::Outcome { .. }) {
                    return Err("PYR-ERR-0017|MyraTypeError: err() expects an error payload, not a Result".into());
                }
                Val::Outcome { ok: false, payload: Box::new(args[0].clone()) }
            }
            "split" => {
                if args.is_empty() || args.len() > 2 { return Err("PYR-ERR-0005|ArityError: split(s[, sep]) expects 1 or 2 args".into()); }
                let s = args[0].display();
                if args.len() > 1 { Val::List(s.split(&args[1].display()).map(|p| Val::Str(p.to_string())).collect()) }
                else { Val::List(s.split_whitespace().map(|p| Val::Str(p.to_string())).collect()) }
            }
            "join" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: join(sep, items) expects 2 args".into()); }
                let sep = args[0].display();
                match &args[1] {
                    Val::List(items) => Val::Str(items.iter().map(|i| self.display_val(i)).collect::<Vec<_>>().join(&sep)),
                    _ => return Err("PYR-ERR-0017|MyraTypeError: join() expects list".into()),
                }
            }
            "trim" => {
                if args.is_empty() || args.len() > 2 { return Err("PYR-ERR-0005|ArityError: trim(s[, chars]) expects 1 or 2 args".into()); }
                let s = args[0].display();
                if args.len() == 2 {
                    let chars: Vec<char> = args[1].display().chars().collect();
                    Val::Str(s.trim_matches(&chars[..]).to_string())
                } else {
                    Val::Str(s.trim().to_string())
                }
            }
            "upper" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: upper() expects 1 arg".into()); }
                Val::Str(args[0].display().to_uppercase())
            }
            "lower" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: lower() expects 1 arg".into()); }
                Val::Str(args[0].display().to_lowercase())
            }
            "replace" => {
                if args.len() != 3 { return Err("PYR-ERR-0005|ArityError: replace(s, old, new) expects 3 args".into()); }
                Val::Str(args[0].display().replace(&args[1].display(), &args[2].display()))
            }
            "contains" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: contains(haystack, needle) expects 2 args".into()); }
                match &args[0] {
                    Val::Str(s) => Val::Bool(s.contains(&args[1].display())),
                    Val::List(l) => Val::Bool(l.iter().any(|x| vals_eq(x, &args[1]))),
                    Val::Dict(d) => Val::Bool(d.contains_key(&args[1].display())),
                    _ => return Err("PYR-ERR-0017|MyraTypeError: contains() unsupported type".into()),
                }
            }
            "starts_with" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: starts_with(s, prefix) expects 2 args".into()); }
                Val::Bool(args[0].display().starts_with(&args[1].display()))
            }
            "ends_with" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: ends_with(s, suffix) expects 2 args".into()); }
                Val::Bool(args[0].display().ends_with(&args[1].display()))
            }
            "fmt" => {
                if args.is_empty() { return Err("PYR-ERR-0005|ArityError: fmt(template, *args) expects at least 1 arg".into()); }
                let tmpl = match &args[0] {
                    Val::Str(s) => s.clone(),
                    _ => return Err("PYR-ERR-0017|MyraTypeError: fmt() expects a template string".into()),
                };
                let formatted_args: Vec<String> = args[1..].iter().map(|a| self.display_val(a)).collect();
                Val::Str(fmt_template(&tmpl, &formatted_args)?)
            }
            "read_file" => {
                if !self.allow_file_io { return Err("PYR-ERR-0018|IOError: read_file() disabled in sandbox mode".into()); }
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: read_file(path) expects 1 arg".into()); }
                let p = args[0].display();
                Val::Str(fs::read_to_string(&p).map_err(|e| format!("PYR-ERR-0018|IOError reading '{}': {}", p, e))?)
            }
            // ---- Stage 2: outbound network (sandbox-gated via allow_net) ----
            #[cfg(not(target_arch = "wasm32"))]
            "http_get" => {
                self.require_net()?;
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: http_get(url) expects 1 arg".into()); }
                let url = args[0].display();
                let result = net::http_get(&url).map_err(|e| format!("PYR-ERR-0018|{}", e))?;
                json_decode(&result).map_err(|e| format!("PYR-ERR-0018|{}", e))?
            }
            #[cfg(not(target_arch = "wasm32"))]
            "http_post" => {
                self.require_net()?;
                if args.len() != 3 { return Err("PYR-ERR-0005|ArityError: http_post(url, body, content_type) expects 3 args".into()); }
                let url = args[0].display();
                let body = args[1].display();
                let content_type = args[2].display();
                let result = net::http_post(&url, &body, &content_type).map_err(|e| format!("PYR-ERR-0018|{}", e))?;
                json_decode(&result).map_err(|e| format!("PYR-ERR-0018|{}", e))?
            }
            #[cfg(not(target_arch = "wasm32"))]
            "redis_command" => {
                self.require_net()?;
                if args.len() < 3 { return Err("PYR-ERR-0005|ArityError: redis_command(host, port, command, [args...]) expects 3+ args".into()); }
                let host = args[0].display();
                let port = port_arg(&args[1])?;
                let cmd_args: Vec<String> = args[2..].iter().map(|a| a.display()).collect();
                let result = net::redis_command(&host, port, &cmd_args).map_err(|e| format!("PYR-ERR-0018|{}", e))?;
                json_decode(&result).map_err(|e| format!("PYR-ERR-0018|{}", e))?
            }
            #[cfg(not(target_arch = "wasm32"))]
            "pg_query" => {
                self.require_net()?;
                if args.len() != 5 { return Err("PYR-ERR-0005|ArityError: pg_query(host, port, user, database, query) expects 5 args".into()); }
                let host = args[0].display();
                let port = port_arg(&args[1])?;
                let user = args[2].display();
                let database = args[3].display();
                let query = args[4].display();
                let password = env::var("MIRAPGL_PG_PASSWORD").unwrap_or_default();
                let result = net::pg_query(&host, port, &database, &user, &password, &query).map_err(|e| format!("PYR-ERR-0018|{}", e))?;
                json_decode(&result).map_err(|e| format!("PYR-ERR-0018|{}", e))?
            }
            "write_file" => {
                if !self.allow_file_io { return Err("PYR-ERR-0018|IOError: write_file() disabled in sandbox mode".into()); }
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: write_file(path, text) expects 2 args".into()); }
                let p = args[0].display();
                let content = self.display_val(&args[1]);
                let len = content.len() as i64;
                fs::write(&p, content).map_err(|e| format!("PYR-ERR-0018|IOError writing '{}': {}", p, e))?;
                Val::Int(len)
            }
            "append_file" => {
                if !self.allow_file_io { return Err("PYR-ERR-0018|IOError: append_file() disabled in sandbox mode".into()); }
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: append_file(path, text) expects 2 args".into()); }
                let p = args[0].display();
                let content = self.display_val(&args[1]);
                let len = content.len() as i64;
                let mut f = OpenOptions::new()
                    .create(true)
                    .append(true)
                    .open(&p)
                    .map_err(|e| format!("PYR-ERR-0018|IOError appending '{}': {}", p, e))?;
                f.write_all(content.as_bytes())
                    .map_err(|e| format!("PYR-ERR-0018|IOError appending '{}': {}", p, e))?;
                Val::Int(len)
            }
            "file_exists" => {
                if !self.allow_file_io { return Err("PYR-ERR-0018|IOError: file_exists() disabled in sandbox mode".into()); }
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: file_exists(path) expects 1 arg".into()); }
                let p = args[0].display();
                Val::Bool(Path::new(&p).exists())
            }
            "write_bytes" => {
                if !self.allow_file_io { return Err("PYR-ERR-0018|IOError: write_bytes() disabled in sandbox mode".into()); }
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: write_bytes(path, bytes) expects 2 args".into()); }
                let p = args[0].display();
                match &args[1] {
                    Val::List(items) => {
                        let mut bytes: Vec<u8> = Vec::with_capacity(items.len());
                        for it in items { bytes.push((it.as_f64()? as i64 & 0xff) as u8); }
                        fs::write(&p, &bytes).map_err(|e| format!("PYR-ERR-0018|IOError writing bytes '{}': {}", p, e))?;
                        Val::Int(bytes.len() as i64)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: write_bytes() expects list of ints".into()),
                }
            }
            "ffi_call" => {
                return Err("PYR-ERR-0018|IOError: ffi_call() is only available on the Python host runtime (unsupported in standalone native Rust binary)".into());
            }
            "ord" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: ord() expects 1 arg".into()); }
                let s = args[0].display();
                let ch = s.chars().next().ok_or_else(|| "PYR-ERR-0017|ord() on empty string".to_string())?;
                Val::Int(ch as i64)
            }
            "chr" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: chr() expects 1 arg".into()); }
                let code_i = args[0].as_f64()? as i64;
                if !(0..=0x10FFFF).contains(&code_i) {
                    return Err("PYR-ERR-0015|MathError: chr() invalid code point".into());
                }
                let ch = char::from_u32(code_i as u32).ok_or_else(|| "PYR-ERR-0015|MathError: chr() invalid code point".to_string())?;
                Val::Str(ch.to_string())
            }
            "substr" => {
                if args.len() < 2 || args.len() > 3 { return Err("PYR-ERR-0005|ArityError: substr(s, start[, len]) expects 2 or 3 args".into()); }
                let s = args[0].display();
                let start = (args[1].as_f64()? as i64).max(0) as usize;
                let len_take = if args.len() > 2 { (args[2].as_f64()? as i64).max(0) as usize } else { s.chars().count() };
                Val::Str(s.chars().skip(start).take(len_take).collect())
            }
            "append" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: append(list, item) expects 2 args".into()); }
                match &args[0] {
                    Val::List(l) => { let mut out = l.clone(); out.push(args[1].clone()); Val::List(out) }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: append() expects a list".into()),
                }
            }
            "pop" => {
                if args.is_empty() || args.len() > 3 {
                    return Err("PYR-ERR-0005|ArityError: pop() expects 1..3 args".into());
                }
                match &args[0] {
                    Val::List(l) => {
                        if args.len() > 2 { return Err("PYR-ERR-0005|ArityError: pop(list[, index]) expects 1 or 2 args".into()); }
                        if l.is_empty() { return Err("PYR-ERR-0016|BoundsError: pop() from empty list".into()); }
                        let idx = if args.len() == 2 { args[1].as_f64()? as i64 } else { -1 };
                        let pos = Self::resolve_index(l.len(), idx)?;
                        l[pos].clone()
                    }
                    Val::Dict(d) => {
                        if args.len() < 2 { return Err("PYR-ERR-0017|MyraTypeError: pop() on dict requires a key".into()); }
                        let k = self.display_val(&args[1]);
                        if let Some(v) = d.get(&k) {
                            v.clone()
                        } else if args.len() == 3 {
                            args[2].clone()
                        } else {
                            return Err(format!("PYR-ERR-0016|BoundsError: key '{}' not found in dict", k));
                        }
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: pop() expects a list or dict".into()),
                }
            }
            "extend" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: extend(list, other) expects 2 args".into()); }
                match &args[0] {
                    Val::List(l) => {
                        let mut out = l.clone();
                        out.extend(iter_to_vec(&args[1], "extend")?);
                        Val::List(out)
                    }
                    _ => return Err("PYR-ERR-0017|MyraTypeError: extend() expects a list as first argument".into()),
                }
            }
            "bit_and" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: bit_and(a, b) expects 2 args".into()); }
                Val::Int((args[0].as_f64()? as i64) & (args[1].as_f64()? as i64))
            }
            "bit_or" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: bit_or(a, b) expects 2 args".into()); }
                Val::Int((args[0].as_f64()? as i64) | (args[1].as_f64()? as i64))
            }
            "bit_xor" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: bit_xor(a, b) expects 2 args".into()); }
                Val::Int((args[0].as_f64()? as i64) ^ (args[1].as_f64()? as i64))
            }
            "bit_shl" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: bit_shl(a, shift) expects 2 args".into()); }
                let a = args[0].as_f64()? as i64;
                let shift = args[1].as_f64()? as i64;
                if !(0..64).contains(&shift) {
                    return Err(format!("PYR-ERR-0015|MathError: bit_shl() shift {} out of range [0, 63]", shift));
                }
                Val::Int(a << (shift as u32))
            }
            "bit_shr" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: bit_shr(a, shift) expects 2 args".into()); }
                let a = args[0].as_f64()? as i64;
                let shift = args[1].as_f64()? as i64;
                if !(0..64).contains(&shift) {
                    return Err(format!("PYR-ERR-0015|MathError: bit_shr() shift {} out of range [0, 63]", shift));
                }
                Val::Int(a >> (shift as u32))
            }
            "move" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: move() expects 1 arg".into()); }
                args[0].clone()
            }
            "uncertain" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: uncertain(val, tol) expects 2 args".into()); }
                self.make_uncertain(args[0].clone(), args[1].clone())?
            }
            "tmr" => {
                if args.is_empty() || args.len() > 2 { return Err("PYR-ERR-0005|ArityError: tmr(value[, label]) expects 1 or 2 args".into()); }
                let id = self.tmrs.len();
                self.tmrs.push(TmrVal::new(args[0].clone()));
                Val::Tmr(id)
            }
            "inject_fault" => {
                if args.len() != 3 { return Err("PYR-ERR-0005|ArityError: inject_fault(tmr, slot, bad_value) expects 3 args".into()); }
                if let Val::Tmr(id) = args[0] {
                    let slot = args[1].as_f64()? as usize;
                    if slot > 2 { return Err("PYR-ERR-0016|BoundsError: TMR slot must be 0, 1, or 2".into()); }
                    self.tmrs[id].replicas[slot] = Box::new(args[2].clone());
                    Val::Tmr(id)
                } else { return Err("PYR-ERR-0017|MyraTypeError: inject_fault() expects TMR value".into()); }
            }
            "read" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: read() expects 1 arg".into()); }
                if let Val::Tmr(id) = args[0] { self.tmrs[id].scrub()? } else { args[0].clone() }
            }
            "link_delay" => {
                if args.len() != 2 { return Err("PYR-ERR-0005|ArityError: link_delay(channel, delay) expects 2 args".into()); }
                let ch = args[0].display();
                let secs = args[1].as_si_or_f64()?;
                self.dtn_delays.insert(ch, secs);
                Val::NoneVal
            }
            "advance_clock" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: advance_clock(duration) expects 1 arg".into()); }
                let secs = args[0].as_si_or_f64()?;
                self.dtn_clock_s += secs;
                Val::Qty(Quantity { si: self.dtn_clock_s, dim: [0, 1, 0, 0, 0], unit: Some("s".into()) })
            }
            "clock" => {
                if !args.is_empty() { return Err("PYR-ERR-0005|ArityError: clock() expects 0 args".into()); }
                Val::Qty(Quantity { si: self.dtn_clock_s, dim: [0, 1, 0, 0, 0], unit: Some("s".into()) })
            }
            "pending_bundles" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: pending_bundles(channel) expects 1 arg".into()); }
                Val::Int(self.dtn_queues.get(&args[0].display()).map(|q| q.len()).unwrap_or(0) as i64)
            }
            "dropped_bundles" => {
                if !args.is_empty() { return Err("PYR-ERR-0005|ArityError: dropped_bundles() expects 0 args".into()); }
                Val::Int(self.dtn_dropped as i64)
            }
            "spend" => {
                if args.len() != 1 { return Err("PYR-ERR-0005|ArityError: spend(energy) expects 1 arg".into()); }
                let j = args[0].as_si_or_f64()?;
                if let Some((Some(ref mut rem), _)) = self.budget_stack.last_mut() {
                    *rem -= j;
                    if *rem < 0.0 { return Err("PYR-ERR-0013|BudgetError: energy budget exhausted".into()); }
                }
                Val::NoneVal
            }
            _ => return Ok(None),
        };
        Ok(Some(out))
    }
    fn eval_uncertain_bin(&self, l: Val, op: &str, r: Val) -> Result<Val, String> {
        let unwrap = |v: Val| -> Result<(Val, Val), String> {
            match v {
                Val::Uncertain(val, tol) => Ok((*val, *tol)),
                Val::Qty(q) => Ok((Val::Qty(q.clone()), Val::Qty(Quantity { si: 0.0, dim: q.dim, unit: q.unit }))),
                Val::Int(n) => Ok((Val::Float(n as f64), Val::Float(0.0))),
                Val::Float(f) => Ok((Val::Float(f), Val::Float(0.0))),
                _ => Err("PYR-ERR-0017|MyraTypeError: unsupported uncertain operand".into()),
            }
        };
        let (a, da) = unwrap(l)?;
        let (b, db) = unwrap(r)?;
        match op {
            "+" => Ok(Val::Uncertain(Box::new(self.eval_bin(a, "+", b)?), Box::new(self.eval_bin(da, "+", db)?))),
            "-" => Ok(Val::Uncertain(Box::new(self.eval_bin(a, "-", b)?), Box::new(self.eval_bin(da, "+", db)?))),
            "*" => {
                let alo = self.eval_bin(a.clone(), "-", da.clone())?;
                let ahi = self.eval_bin(a, "+", da)?;
                let blo = self.eval_bin(b.clone(), "-", db.clone())?;
                let bhi = self.eval_bin(b, "+", db)?;
                let corners = [
                    self.eval_bin(alo.clone(), "*", blo.clone())?,
                    self.eval_bin(alo, "*", bhi.clone())?,
                    self.eval_bin(ahi.clone(), "*", blo)?,
                    self.eval_bin(ahi, "*", bhi)?,
                ];
                let mut pmin = corners[0].clone();
                let mut pmax = corners[0].clone();
                for c in &corners[1..] {
                    if self.eval_bin(c.clone(), "<", pmin.clone())?.truthy() { pmin = c.clone(); }
                    if self.eval_bin(c.clone(), ">", pmax.clone())?.truthy() { pmax = c.clone(); }
                }
                let center = self.eval_bin(self.eval_bin(pmin.clone(), "+", pmax.clone())?, "/", Val::Float(2.0))?;
                let tol = self.eval_bin(self.eval_bin(pmax, "-", pmin)?, "/", Val::Float(2.0))?;
                Ok(Val::Uncertain(Box::new(center), Box::new(tol)))
            }
            "/" => {
                let blo = self.eval_bin(b.clone(), "-", db.clone())?;
                let bhi = self.eval_bin(b, "+", db)?;
                if blo.as_si_or_f64()? <= 0.0 && bhi.as_si_or_f64()? >= 0.0 {
                    return Err("PYR-ERR-0015|MathError: division by uncertain interval straddling zero".into());
                }
                let alo = self.eval_bin(a.clone(), "-", da.clone())?;
                let ahi = self.eval_bin(a, "+", da)?;
                let corners = [
                    self.eval_bin(alo.clone(), "/", blo.clone())?,
                    self.eval_bin(alo, "/", bhi.clone())?,
                    self.eval_bin(ahi.clone(), "/", blo)?,
                    self.eval_bin(ahi, "/", bhi)?,
                ];
                let mut qmin = corners[0].clone();
                let mut qmax = corners[0].clone();
                for c in &corners[1..] {
                    if self.eval_bin(c.clone(), "<", qmin.clone())?.truthy() { qmin = c.clone(); }
                    if self.eval_bin(c.clone(), ">", qmax.clone())?.truthy() { qmax = c.clone(); }
                }
                let center = self.eval_bin(self.eval_bin(qmin.clone(), "+", qmax.clone())?, "/", Val::Float(2.0))?;
                let tol = self.eval_bin(self.eval_bin(qmax, "-", qmin)?, "/", Val::Float(2.0))?;
                Ok(Val::Uncertain(Box::new(center), Box::new(tol)))
            }
            "==" => Ok(Val::Bool(vals_eq(&Val::Uncertain(Box::new(a), Box::new(da)), &Val::Uncertain(Box::new(b), Box::new(db))))),
            "!=" => Ok(Val::Bool(!vals_eq(&Val::Uncertain(Box::new(a), Box::new(da)), &Val::Uncertain(Box::new(b), Box::new(db))))),
            _ => Err(format!("PYR-ERR-0017|MyraTypeError: unsupported '{}' on UncertainValue", op)),
        }
    }
    fn eval_bin(&self, l: Val, op: &str, r: Val) -> Result<Val, String> {
        if op == "in" || op == "not in" {
            let found = match &r {
                Val::List(lst) => lst.iter().any(|x| vals_eq(&l, x)),
                Val::Dict(map) => map.contains_key(&l.display()),
                Val::Str(s) => s.contains(&l.display()),
                _ => return Err(format!("PYR-ERR-0017|MyraTypeError: invalid right operand for '{}'", op)),
            };
            return Ok(Val::Bool(if op == "not in" { !found } else { found }));
        }
        if matches!((&l, &r), (Val::Uncertain(_, _), _) | (_, Val::Uncertain(_, _))) {
            return self.eval_uncertain_bin(l, op, r);
        }
        if matches!((&l, &r), (Val::Qty(_), _) | (_, Val::Qty(_))) {
            return match (l, r, op) {
                (Val::Qty(a), Val::Qty(b), "+") => {
                    if a.dim != b.dim { return Err(format!("PYR-ERR-0001|UnitError: cannot combine [{}] with [{}]", format_dim(a.dim), format_dim(b.dim))); }
                    Ok(Val::Qty(Quantity { si: a.si + b.si, dim: a.dim, unit: a.unit }))
                }
                (Val::Qty(a), Val::Qty(b), "-") => {
                    if a.dim != b.dim { return Err(format!("PYR-ERR-0001|UnitError: cannot combine [{}] with [{}]", format_dim(a.dim), format_dim(b.dim))); }
                    Ok(Val::Qty(Quantity { si: a.si - b.si, dim: a.dim, unit: a.unit }))
                }
                (Val::Qty(a), Val::Qty(b), "*") => Ok(Val::Qty(Quantity { si: a.si * b.si, dim: dim_add(a.dim, b.dim), unit: None })),
                (Val::Qty(a), Val::Qty(b), "/") => {
                    if b.si == 0.0 { return Err("PYR-ERR-0015|MathError: division by zero".into()); }
                    Ok(Val::Qty(Quantity { si: a.si / b.si, dim: dim_sub(a.dim, b.dim), unit: None }))
                }
                (Val::Qty(a), Val::Qty(b), "//") => {
                    if a.dim != b.dim { return Err(format!("PYR-ERR-0001|UnitError: cannot floor-divide [{}] by [{}]", format_dim(a.dim), format_dim(b.dim))); }
                    if b.si == 0.0 { return Err("PYR-ERR-0015|MathError: floor division by zero".into()); }
                    Ok(Val::Int((a.si / b.si).floor() as i64))
                }
                (Val::Qty(a), Val::Int(n), "**") => {
                    if n < 0 && a.si == 0.0 { return Err("PYR-ERR-0015|MathError: zero quantity negative power".into()); }
                    Ok(Val::Qty(Quantity { si: a.si.powi(n as i32), dim: dim_scale(a.dim, n as i32), unit: None }))
                }
                (Val::Qty(a), Val::Int(n), "*") => Ok(Val::Qty(Quantity { si: a.si * n as f64, dim: a.dim, unit: a.unit })),
                (Val::Qty(a), Val::Float(f), "*") => Ok(Val::Qty(Quantity { si: a.si * f, dim: a.dim, unit: a.unit })),
                (Val::Int(n), Val::Qty(b), "*") => Ok(Val::Qty(Quantity { si: n as f64 * b.si, dim: b.dim, unit: b.unit })),
                (Val::Float(f), Val::Qty(b), "*") => Ok(Val::Qty(Quantity { si: f * b.si, dim: b.dim, unit: b.unit })),
                (Val::Qty(a), Val::Int(n), "/") => {
                    if n == 0 { return Err("PYR-ERR-0015|MathError: division by zero".into()); }
                    Ok(Val::Qty(Quantity { si: a.si / n as f64, dim: a.dim, unit: a.unit }))
                }
                (Val::Qty(a), Val::Float(f), "/") => {
                    if f == 0.0 { return Err("PYR-ERR-0015|MathError: division by zero".into()); }
                    Ok(Val::Qty(Quantity { si: a.si / f, dim: a.dim, unit: a.unit }))
                }
                (Val::Qty(a), n @ (Val::Int(_) | Val::Float(_)), "//") => {
                    let n = n.as_f64()?;
                    if n == 0.0 { return Err("PYR-ERR-0015|MathError: floor division by zero".into()); }
                    Ok(Val::Qty(Quantity::from_unit_opt((a.number_opt(Some(&self.custom_units)) / n).floor(), a.unit.as_deref().unwrap_or("m"), Some(&self.custom_units))?))
                }
                (Val::Qty(a), Val::Qty(b), "<" | ">" | "<=" | ">=" | "==" | "!=") => {
                    if a.dim != b.dim { return Err(format!("PYR-ERR-0001|UnitError: cannot compare [{}] with [{}]", format_dim(a.dim), format_dim(b.dim))); }
                    let res = match op {
                        "<" => a.si < b.si, ">" => a.si > b.si, "<=" => a.si <= b.si, ">=" => a.si >= b.si,
                        "==" => (a.si - b.si).abs() < 1e-9, "!=" => (a.si - b.si).abs() >= 1e-9, _ => false,
                    };
                    Ok(Val::Bool(res))
                }
                (Val::Qty(a), Val::Int(0), "==") | (Val::Int(0), Val::Qty(a), "==") => Ok(Val::Bool(a.si.abs() < 1e-9)),
                (Val::Qty(a), Val::Int(0), "!=") | (Val::Int(0), Val::Qty(a), "!=") => Ok(Val::Bool(a.si.abs() >= 1e-9)),
                (Val::Qty(a), Val::Float(f), "==") | (Val::Float(f), Val::Qty(a), "==") if f == 0.0 => Ok(Val::Bool(a.si.abs() < 1e-9)),
                (Val::Qty(a), Val::Float(f), "!=") | (Val::Float(f), Val::Qty(a), "!=") if f == 0.0 => Ok(Val::Bool(a.si.abs() >= 1e-9)),
                (_, _, "==") => Ok(Val::Bool(false)),
                (_, _, "!=") => Ok(Val::Bool(true)),
                _ => Err(format!("PYR-ERR-0001|UnitError: unsupported '{}' on quantities", op)),
            };
        }
        match (l, r, op) {
            (Val::Int(a), Val::Int(b), "+") => a.checked_add(b).map(Val::Int).ok_or_else(|| "PYR-ERR-0015|OverflowError: integer overflow in '+'".into()),
            (Val::Int(a), Val::Int(b), "-") => a.checked_sub(b).map(Val::Int).ok_or_else(|| "PYR-ERR-0015|OverflowError: integer overflow in '-'".into()),
            (Val::Int(a), Val::Int(b), "*") => a.checked_mul(b).map(Val::Int).ok_or_else(|| "PYR-ERR-0015|OverflowError: integer overflow in '*'".into()),
            (Val::Int(a), Val::Int(b), "/") => {
                if b == 0 { return Err("PYR-ERR-0015|MathError: division by zero".into()); }
                Ok(Val::Float(a as f64 / b as f64))
            }
            (Val::Int(a), Val::Int(b), "//") => {
                if b == 0 { return Err("PYR-ERR-0015|MathError: floor division by zero".into()); }
                // Floor toward negative infinity, like the reference interpreter.
                let q = a.checked_div(b).ok_or("PYR-ERR-0015|OverflowError: integer overflow in '//'")?;
                Ok(Val::Int(if a % b != 0 && (a < 0) != (b < 0) { q - 1 } else { q }))
            }
            (Val::Int(a), Val::Int(b), "**") => {
                if b < 0 {
                    if a == 0 {
                        Err("PYR-ERR-0015|MathError: zero raised to negative power".into())
                    } else {
                        Ok(Val::Float((a as f64).powf(b as f64)))
                    }
                } else if a != 0 && a != 1 && a != -1 && b > 100_000 {
                    Err(format!("PYR-ERR-0015|MathError: Exponent {} too large for integer power", b))
                } else {
                    match u32::try_from(b).ok().and_then(|exp| a.checked_pow(exp)) {
                        Some(v) => Ok(Val::Int(v)),
                        None => Err("PYR-ERR-0015|OverflowError: integer overflow in '**'".into()),
                    }
                }
            }
            (Val::Int(a), Val::Int(b), "%") => {
                if b == 0 { return Err("PYR-ERR-0015|MathError: modulo by zero".into()); }
                // The result takes the divisor's sign, like the reference interpreter.
                let r = a.wrapping_rem(b);
                Ok(Val::Int(if r != 0 && (r < 0) != (b < 0) { r + b } else { r }))
            }
            (Val::Int(a), Val::Int(b), "<") => Ok(Val::Bool(a < b)),
            (Val::Int(a), Val::Int(b), ">") => Ok(Val::Bool(a > b)),
            (Val::Int(a), Val::Int(b), "<=") => Ok(Val::Bool(a <= b)),
            (Val::Int(a), Val::Int(b), ">=") => Ok(Val::Bool(a >= b)),
            (Val::Str(a), Val::Str(b), "+") => {
            self.charge(((a.len() + b.len()) / 16) as u64)?;
            if a.len().saturating_add(b.len()) > 10_000_000 {
                Err("PYR-ERR-0013|BudgetError: Sequence concatenation size exceeds limit (10,000,000)".into())
            } else {
                Ok(Val::Str(a + &b))
            }
        },
            (Val::Str(s), Val::Int(n), "*") | (Val::Int(n), Val::Str(s), "*") => {
                if n <= 0 {
                    Ok(Val::Str(String::new()))
                } else {
                    let count = n as usize;
                    if s.len().saturating_mul(count) > 10_000_000 {
                        Err("PYR-ERR-0005|BudgetError: Sequence repetition size exceeds limit (10,000,000)".into())
                    } else {
                        Ok(Val::Str(s.repeat(count)))
                    }
                }
            }
            (Val::List(mut a), Val::List(b), "+") => { self.charge((a.len() + b.len()) as u64)?; a.extend(b); Ok(Val::List(a)) }
            (a, b, "==") => Ok(Val::Bool(vals_eq(&a, &b))),
            (a, b, "!=") => Ok(Val::Bool(!vals_eq(&a, &b))),
            (a, b, "+") => Ok(Val::Float(a.as_f64()? + b.as_f64()?)),
            (a, b, "-") => Ok(Val::Float(a.as_f64()? - b.as_f64()?)),
            (a, b, "*") => Ok(Val::Float(a.as_f64()? * b.as_f64()?)),
            (a, b, "**") => Ok(Val::Float(a.as_f64()?.powf(b.as_f64()?))),
            (a @ (Val::Int(_) | Val::Float(_)), b @ (Val::Int(_) | Val::Float(_)), "%") => {
                let (x, y) = (a.as_f64()?, b.as_f64()?);
                if y == 0.0 { return Err("PYR-ERR-0015|MathError: modulo by zero".into()); }
                let r = x % y;
                // A zero result carries the divisor's sign, like the reference.
                Ok(Val::Float(if r == 0.0 { 0f64.copysign(y) } else if (r < 0.0) != (y < 0.0) { r + y } else { r }))
            }
            (a, b, "//") => {
                let d = b.as_f64()?;
                if d == 0.0 { return Err("PYR-ERR-0015|MathError: floor division by zero".into()); }
                Ok(Val::Float((a.as_f64()? / d).floor()))
            }
            (a, b, "/") => {
                let d = b.as_f64()?;
                if d == 0.0 { return Err("PYR-ERR-0015|MathError: division by zero".into()); }
                Ok(Val::Float(a.as_f64()? / d))
            }
            (a, b, "<") => Ok(Val::Bool(a.as_f64()? < b.as_f64()?)),
            (a, b, ">") => Ok(Val::Bool(a.as_f64()? > b.as_f64()?)),
            (a, b, "<=") => Ok(Val::Bool(a.as_f64()? <= b.as_f64()?)),
            (a, b, ">=") => Ok(Val::Bool(a.as_f64()? >= b.as_f64()?)),
            _ => Err(format!("PYR-ERR-0017|MyraTypeError: unsupported operator '{}'", op)),
        }
    }
}

fn run_source(source: &str, rt: &mut Runtime) -> Result<(), String> {
    let toks = lex(source)?;
    let stmts = Parser { toks, pos: 0, depth: 0 }.parse_program()?;
    rt.run(&stmts)?;
    Ok(())
}

/// Run a program capturing its print output (C-ABI / daemon / wasm embedding path).
pub fn run_source_captured(source: &str, rt: &mut Runtime) -> Result<Vec<String>, String> {
    rt.capture = Some(Vec::new());
    let result = run_source(source, rt);
    let lines = rt.capture.take().unwrap_or_default();
    result.map(|_| lines)
}

/// Step ceiling for the C-ABI, daemon and wasm surfaces.
pub const SANDBOX_MAX_STEPS: u64 = 1_000_000;
const MAX_SANDBOX_SOURCE_BYTES: usize = 1024 * 1024;
// Reserved, not committed: pages are only used when evaluation recurses.
#[cfg(not(target_arch = "wasm32"))]
const EVAL_STACK_BYTES: usize = 256 * 1024 * 1024;

pub struct Evaluation {
    pub elapsed_ms: f64,
    pub result: Result<Vec<String>, String>,
}

impl Evaluation {
    pub fn to_json(&self) -> String {
        let (passed, field) = match &self.result {
            Ok(lines) => {
                let items: Vec<String> = lines.iter().map(|line| json_escape(line)).collect();
                (true, format!("\"output\":[{}]", items.join(",")))
            }
            Err(err) => (false, format!("\"error\":{}", json_escape(err))),
        };
        format!("{{\"passed\":{},\"elapsed_ms\":{:.3},{}}}", passed, self.elapsed_ms, field)
    }
}

/// Sandboxed evaluation without timing: no file I/O, no network, bounded steps.
/// `req`, when given, is bound as the variable `__req`.
fn run_sandboxed(source: &str, req: Option<Val>) -> Result<Vec<String>, String> {
    if source.len() > MAX_SANDBOX_SOURCE_BYTES {
        return Err("PYR-ERR-0013|BudgetError: source exceeds 1 MiB".into());
    }
    let mut rt = Runtime::new();
    rt.allow_file_io = false;
    rt.allow_net = false;
    rt.max_steps.set(Some(SANDBOX_MAX_STEPS));
    if let Some(value) = req {
        rt.define("__req".to_string(), value, false)?;
    }
    run_source_captured(source, &mut rt)
}

/// The GNU toolchain's `pow` uses the x87 unit, which Windows starts at reduced
/// precision on every thread but the first, so `2.5 ** 2.5` would differ there.
#[cfg(all(windows, target_env = "gnu", target_arch = "x86_64"))]
fn restore_float_precision() {
    // SAFETY: `fninit` only resets the x87 state, which holds no live values here.
    unsafe { std::arch::asm!("fninit", options(nomem, nostack)) };
}

#[cfg(all(not(target_arch = "wasm32"), not(all(windows, target_env = "gnu", target_arch = "x86_64"))))]
fn restore_float_precision() {}

/// Run `job` on a thread with a large stack so deep evaluation cannot abort the host.
#[cfg(not(target_arch = "wasm32"))]
fn on_big_stack<T: Send>(job: impl FnOnce() -> T + Send) -> Result<T, String> {
    std::thread::scope(|scope| {
        std::thread::Builder::new()
            .stack_size(EVAL_STACK_BYTES)
            .spawn_scoped(scope, || {
                restore_float_precision();
                job()
            })
            .map_err(|e| format!("cannot start evaluation thread: {}", e))?
            .join()
            .map_err(|_| "internal panic during evaluation".to_string())
    })
}

/// `run_sandboxed` plus panic isolation, a large stack and wall-clock timing.
#[cfg(not(target_arch = "wasm32"))]
fn evaluate_sandboxed(source: &str, req: Option<Val>) -> Evaluation {
    let started = std::time::Instant::now();
    let result = on_big_stack(|| run_sandboxed(source, req)).and_then(|result| result);
    Evaluation { elapsed_ms: started.elapsed().as_secs_f64() * 1000.0, result }
}

/// Evaluate `source` in the sandbox (no file I/O, no network, bounded steps).
/// This is the entry point for hosts that link the Rust library directly.
#[cfg(not(target_arch = "wasm32"))]
#[allow(dead_code)] // library API; the CLI binary does not call it
pub fn evaluate(source: &str) -> Evaluation {
    evaluate_sandboxed(source, None)
}

/// wasm32 has neither threads nor a clock here, so the host measures time.
#[cfg(target_arch = "wasm32")]
pub fn evaluate(source: &str) -> Evaluation {
    Evaluation { elapsed_ms: 0.0, result: run_sandboxed(source, None) }
}

#[cfg(not(target_arch = "wasm32"))]
fn port_arg(v: &Val) -> Result<u16, String> {
    match v {
        Val::Int(n) if (1..=65535).contains(n) => Ok(*n as u16),
        _ => Err("PYR-ERR-0017|MyraTypeError: port must be an integer from 1 to 65535".into()),
    }
}

// std::net and threads have no counterpart on wasm32-unknown-unknown; these
// surfaces are native-only. The wasm crate (native/mirapgl-wasm) depends on
// this library for in-browser evaluation.
#[cfg(not(target_arch = "wasm32"))]
mod cabi;
#[cfg(not(target_arch = "wasm32"))]
mod daemon;
#[cfg(not(target_arch = "wasm32"))]
mod net;

#[cfg(not(target_arch = "wasm32"))]
fn parse_serve_args(args: &[&String]) -> Result<(String, u16), String> {
    let (mut host, mut port) = ("127.0.0.1".to_string(), 8081u16);
    let mut it = args.iter();
    while let Some(flag) = it.next() {
        let value = it.next().ok_or_else(|| format!("{} needs a value", flag))?;
        match flag.as_str() {
            "--host" => host = value.to_string(),
            "--port" => port = value.parse().map_err(|_| format!("invalid port '{}'", value))?,
            other => return Err(format!("unknown serve option '{}'", other)),
        }
    }
    Ok((host, port))
}

fn main() {
    // Deep recursion needs more than the 1 MiB Windows main-thread stack.
    #[cfg(not(target_arch = "wasm32"))]
    if let Err(e) = on_big_stack(run_cli) {
        eprintln!("[MIRAPGL] {}", e);
        process::exit(1);
    }
}

#[cfg(not(target_arch = "wasm32"))]
fn run_cli() {
    let args: Vec<String> = env::args().collect();
    let json_mode = args.iter().any(|a| a == "--json");
    let positional: Vec<&String> = args[1..].iter().filter(|a| *a != "--json").collect();

    if positional.is_empty() || positional[0] == "repl" {
        println!("MiraPGL Native v{} (Standalone Binary — Zero Python, Zero GC)", GENERATED_NATIVE_VERSION);
        println!("Type 'exit' to quit.");
        let mut rt = Runtime::new();
        let stdin = io::stdin();
        loop {
            print!("mirapgl> ");
            let _ = io::stdout().flush();
            let mut line = String::new();
            if stdin.lock().read_line(&mut line).unwrap_or(0) == 0 { break; }
            let trimmed = line.trim();
            if trimmed == "exit" || trimmed == "quit" { break; }
            if trimmed.is_empty() { continue; }
            if let Err(e) = run_source(trimmed, &mut rt) { eprintln!("[MIRAPGL] {}", e); }
        }
        return;
    }
    if positional[0] == "serve" {
        if let Err(e) = parse_serve_args(&positional[1..]).and_then(|(host, port)| daemon::serve(&host, port)) {
            eprintln!("[MIRAPGL] {}", e);
            process::exit(1);
        }
        return;
    }
    if positional[0] == "--help" || positional[0] == "-h" || positional[0] == "help" {
        println!("MiraPGL Native Standalone v{} - A Bot Friend", GENERATED_NATIVE_VERSION);
        println!("Usage:");
        println!("  mirapgl <file.mj> [--json]   Run a MiraPGL program");
        println!("  mirapgl serve [--host H] [--port P]   Start JSON evaluation daemon with /metrics");
        println!("  mirapgl repl                     Start interactive prompt");
        println!("  mirapgl version [--json]         Show version info");
        println!("  mirapgl --help                   Show this help message");
        println!("Env:");
        println!("  MIRAPGL_NO_FILE_IO=1             Disable read_file/write_file/write_bytes (sandbox)");
        println!("  MIRAPGL_ALLOW_NET=1              Enable http_get/http_post/redis_command/pg_query (no TLS)");
        return;
    }
    if positional[0] == "version" || positional[0] == "--version" {
        if json_mode {
            println!("{{\"native_bin\":\"{}\",\"mirapgl_lang\":\"{}\",\"zero_python\":true,\"zero_gc\":true,\"single_source_spec\":true}}", GENERATED_NATIVE_VERSION, GENERATED_MIRAPGL_VERSION);
        } else {
            println!("MiraPGL Native Standalone v{} (from spec/versions.json)", GENERATED_NATIVE_VERSION);
            println!("  runtime         v{}  (Zero Python, Zero GC, Zero External Crates)", GENERATED_NATIVE_VERSION);
            println!("  stdlib-native   v{}  (5D units generated from spec/units.json via build.rs)", GENERATED_NATIVE_VERSION);
            println!("  mirapgl-lang    v{}", GENERATED_MIRAPGL_VERSION);
        }
        return;
    }
    let path = positional[0];
    let source = match fs::read_to_string(path) {
        Ok(s) => s,
        Err(e) => {
            if json_mode {
                println!("{{\"passed\":false,\"error\":{}}}", json_escape(&format!("Error reading '{}': {}", path, e)));
            } else {
                eprintln!("Error reading '{}': {}", path, e);
            }
            process::exit(1);
        }
    };
    let mut rt = Runtime::new();
    match run_source(&source, &mut rt) {
        Ok(()) => {
            if json_mode {
                println!("{{\"passed\":true,\"file\":{},\"version\":\"{}\"}}", json_escape(path), GENERATED_NATIVE_VERSION);
            }
        }
        Err(e) => {
            if json_mode {
                println!("{{\"passed\":false,\"file\":{},\"error\":{},\"version\":\"{}\"}}", json_escape(path), json_escape(&e), GENERATED_NATIVE_VERSION);
            } else {
                eprintln!("[MIRAPGL] {}", e);
            }
            process::exit(1);
        }
    }
}
